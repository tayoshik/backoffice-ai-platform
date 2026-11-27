"""T130 synthetics: no Azure tokens, Service Bus, or Cosmos network I/O."""
from __future__ import annotations
import copy
import fcntl
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest

from boai.azure_rest import CosmosRest, ProtocolBlocked, Response, ServiceBusRest
from boai.blob_blocks import create_plan
from boai.intake_saga import DurableIntakeSaga
from boai.outbox_dispatch import DurableOutboxDispatcher, classify_scan_or_dlq_observation
from test_t129_intake_saga import FakeBlob


class SyntheticCosmos(CosmosRest):
    host='cosmosacct.documents.azure.com'
    path='/dbs/backoffice/colls/document-outbox/docs'
    def __init__(self):
        self.records={}
        self.posts=0
        self.reads=0
        self.puts=0
        self.put_failure=None
        self.attempt_log=[]
    def atomic_document_outbox(self, *, partition_key, document, outbox):
        self.posts+=1
        self.records[document['id']]=dict(document, _etag='"doc0"')
        self.records[outbox['id']]=dict(outbox, _etag='"out0"')
        return {'state':'COMMITTED_CONFIRMED_OFFLINE_PROTOCOL'}
    def get_optional_metadata(self, *, partition_key, doc_id):
        self.reads+=1
        val=self.records.get(doc_id)
        return copy.deepcopy(val) if val is not None else None
    def replace_if_match(self, *, partition_key, document, etag):
        self.puts+=1
        self.attempt_log.append({'pk':partition_key,'doc':copy.deepcopy(document),'etag':etag})
        if self.put_failure=='before':
            raise ProtocolBlocked('NETWORK_UNAVAILABLE')
        old=self.records.get(document['id'])
        if not old or etag!=old.get('_etag'):
            raise ProtocolBlocked('REMOTE_HTTP_REJECTED')
        self.records[document['id']]=dict(document,_etag='"out1"')
        if self.put_failure=='after':
            raise ProtocolBlocked('NETWORK_UNAVAILABLE')
        if self.put_failure=='crash':
            raise SystemExit('Crash after Cosmos ETag PUT')
        if self.put_failure=='wrongstatus':
            return Response(201,{},b'')
        return Response(200,{},b'')


class SyntheticBus(ServiceBusRest):
    host='jobsnamespace.servicebus.windows.net'
    path='/document-jobs/messages'
    def __init__(self):
        self.posts=0
        self.messages=[]
        self.fail=None
    def send(self,message_id,payload):
        self.posts+=1
        if self.fail=='before':
            raise ProtocolBlocked('NETWORK_UNAVAILABLE')
        self.messages.append((message_id,copy.deepcopy(payload)))
        if self.fail=='after':
            raise ProtocolBlocked('NETWORK_UNAVAILABLE')
        if self.fail=='crash':
            raise SystemExit('Crash after Broker POST')
        if self.fail=='200':
            return Response(200,{},b'')
        return Response(201,{},b'')


class DispatchTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='t130-dispatch-')
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.source=self.root/'source.txt'
        self.source.write_bytes(b'T130 offline source only. '*23)
        self.plan=create_plan(self.source,'file0001',block_bytes=65536)
        self.blob=FakeBlob()
        self.cosmos=SyntheticCosmos()
        self.bus=SyntheticBus()
        self.saga=DurableIntakeSaga(self.root/'source-saga.sqlite',self.blob,self.cosmos)
        data={'contentSha256':self.plan['source_sha256'],'blobId':self.plan['blob_id'],
              'blobSize':self.plan['size'],'uploadId':self.plan['upload_id'],
              'storageAccount':'blobacct1','blobContainer':'quarantine'}
        self.doc=dict(id='doc0001',partitionKey='dept001',recordType='Document',status='PENDING_SCAN',**data)
        self.out=dict(id='out0001',partitionKey='dept001',recordType='Outbox',status='PENDING_DISPATCH',
                      eventType='SCAN_REQUESTED',documentId='doc0001',**data)
        self.saga.register('sourcecase1',self.plan,'dept001',self.doc,self.out)
        self.dispatch_path=self.root/'dispatch.sqlite'
        self.dispatcher=DurableOutboxDispatcher(self.dispatch_path,saga=self.saga,cosmos=self.cosmos,bus=self.bus)

    def ready(self):
        self.assertEqual(self.saga.resume('sourcecase1',self.source)['state'],
                         'BLOB_AND_COSMOS_REVERIFIED_OFFLINE_ONLY')

    def reg(self):
        return self.dispatcher.register('dispatch01','sourcecase1')

    def run_once(self):
        self.ready();self.reg()
        return self.dispatcher.resume('dispatch01')

    def blocked(self,code,func):
        with self.assertRaises(ProtocolBlocked) as e:
            func()
        self.assertEqual(str(e.exception),code)

    def test_01_requires_T129_verified_source(self):
        self.blocked('SAGA_NOT_VERIFIED_FOR_DISPATCH',self.reg)
        self.assertEqual(self.bus.posts,0)
    def test_02_registration_after_T129_success(self):
        self.ready();x=self.reg()
        self.assertEqual(x['state'],'REGISTERED');self.assertTrue(x['new'])
        self.assertEqual(self.bus.posts,0)
    def test_03_normal_ack_and_cas(self):
        x=self.run_once()
        self.assertEqual(x['state'],'BROKER_ACK_AND_COSMOS_MARK_REVERIFIED_OFFLINE_ONLY')
        self.assertEqual((self.bus.posts,self.cosmos.puts),(1,1))
    def test_04_persisted_state(self):
        self.run_once();self.assertEqual(self.dispatcher.status('dispatch01')['state'],'DISPATCHED_VERIFIED')
    def test_05_broker_message_id_stable(self):
        self.run_once();self.assertEqual(self.bus.messages[0][0],'out0001')
    def test_06_broker_payload_no_secret_bytes(self):
        self.run_once();s=json.dumps(self.bus.messages[0][1]);self.assertNotIn('T130 offline',s)
    def test_07_broker_payload_fields(self):
        self.run_once();m=self.bus.messages[0][1]
        self.assertEqual(m['eventType'],'SCAN_REQUESTED');self.assertEqual(m['documentId'],'doc0001')
        self.assertEqual(m['contentSha256'],self.plan['source_sha256'])
    def test_08_ack_is_not_scan_clearance(self):
        x=self.run_once();self.assertFalse(x['scan_clean']);self.assertFalse(x['consumer_processed'])
    def test_09_completed_reexecution_is_read_only(self):
        self.run_once();x=self.dispatcher.resume('dispatch01')
        self.assertEqual((self.bus.posts,self.cosmos.puts),(1,1));self.assertIn('REVERIFIED',x['state'])
    def test_10_completed_restart_is_read_only(self):
        self.run_once()
        other=DurableOutboxDispatcher(self.dispatch_path,saga=self.saga,cosmos=self.cosmos,bus=self.bus)
        other.resume('dispatch01');self.assertEqual((self.bus.posts,self.cosmos.puts),(1,1))
    def test_11_repeated_identical_registration(self):
        self.ready();self.reg();self.assertFalse(self.reg()['new'])
    def test_12_same_outbox_claimed_by_other_case_denied(self):
        self.ready();self.reg();self.blocked('DISPATCH_IDENTITY_ALREADY_CLAIMED',
                  lambda:self.dispatcher.register('dispatch02','sourcecase1'))
    def test_13_rebind_existing_case_denied(self):
        self.ready();self.reg();self.blocked('DISPATCH_CASE_REBIND_DENIED',
                  lambda:self.dispatcher.register('dispatch01','othercase'))
    def test_14_unknown_case_denied(self):
        self.blocked('DISPATCH_CASE_UNKNOWN',lambda:self.dispatcher.resume('unknown'))
    def test_15_invalid_case_id_denied(self):
        self.blocked('DISPATCH_CASE_ID_INVALID',lambda:self.dispatcher.register('../bad','sourcecase1'))
    def test_16_invalid_source_case_id_denied(self):
        self.blocked('DISPATCH_CASE_ID_INVALID',lambda:self.dispatcher.register('dispatch01','../bad'))
    def test_17_missing_cosmos_pair_before_send(self):
        self.ready();self.reg();del self.cosmos.records['out0001']
        self.blocked('SAGA_COSMOS_PARTIAL_PAIR',lambda:self.dispatcher.resume('dispatch01'))
        self.assertEqual(self.bus.posts,0)
    def test_18_wrong_cosmos_document_hash_blocks(self):
        self.ready();self.reg();self.cosmos.records['doc0001']['contentSha256']='f'*64
        self.blocked('SAGA_COSMOS_PAIR_MISMATCH',lambda:self.dispatcher.resume('dispatch01'))
        self.assertEqual(self.bus.posts,0)
    def test_19_blob_mutation_blocks_sender(self):
        self.ready();self.reg();self.blob.corrupt=True
        self.blocked('BLOB_READBACK_HASH_MISMATCH',lambda:self.dispatcher.resume('dispatch01'))
    def test_20_scan_not_auto_approved(self):
        self.run_once();self.assertEqual(self.cosmos.records['doc0001']['status'],'PENDING_SCAN')
    def test_21_untrusted_scan_status_fails(self):
        self.ready();self.reg();self.cosmos.records['doc0001']['status']='CLEAN'
        self.blocked('SAGA_COSMOS_STATE_UNEXPECTED',lambda:self.dispatcher.resume('dispatch01'))
    def test_22_broker_timeout_before_send_freezes(self):
        self.ready();self.reg();self.bus.fail='before';x=self.dispatcher.resume('dispatch01')
        self.assertIn('UNKNOWN',x['state']);self.assertEqual(self.bus.posts,1)
        self.bus.fail=None;self.dispatcher.resume('dispatch01');self.assertEqual(self.bus.posts,1)
    def test_23_broker_timeout_after_acceptance_freezes(self):
        self.ready();self.reg();self.bus.fail='after';x=self.dispatcher.resume('dispatch01')
        self.assertIn('UNKNOWN',x['state']);self.assertEqual(len(self.bus.messages),1)
        self.dispatcher.resume('dispatch01');self.assertEqual(self.bus.posts,1)
    def test_24_broker_crash_after_acceptance_no_resend(self):
        self.ready();self.reg();self.bus.fail='crash'
        with self.assertRaises(SystemExit):self.dispatcher.resume('dispatch01')
        self.assertEqual(self.dispatcher.status('dispatch01')['state'],'SEND_INTENT')
        self.bus.fail=None;self.dispatcher.resume('dispatch01');self.assertEqual(self.bus.posts,1)
    def test_25_crash_before_broker_POST_no_send(self):
        self.ready();self.reg()
        with self.dispatcher._locked(), self.dispatcher._db() as db:
            self.dispatcher._move(db,'dispatch01','REGISTERED','SEND_INTENT')
        self.dispatcher.resume('dispatch01');self.assertEqual(self.bus.posts,0)
    def test_26_broker_HTTP200_not_confirmed(self):
        self.ready();self.reg();self.bus.fail='200';x=self.dispatcher.resume('dispatch01')
        self.assertIn('UNKNOWN',x['state']);self.assertEqual(self.cosmos.puts,0)
    def test_27_no_cas_without_broker_ack(self):
        self.ready();self.reg();self.bus.fail='before';self.dispatcher.resume('dispatch01')
        self.assertEqual(self.cosmos.records['out0001']['status'],'PENDING_DISPATCH')
    def test_28_cas_if_match_bound_to_latest_etag(self):
        self.run_once();self.assertEqual(self.cosmos.attempt_log[0]['etag'],'"out0"')
    def test_29_cas_only_outbox_updated(self):
        self.run_once();self.assertEqual(self.cosmos.records['doc0001']['status'],'PENDING_SCAN')
        self.assertEqual(self.cosmos.records['out0001']['status'],'DISPATCHED')
    def test_30_ack_marker_identifies_case(self):
        self.run_once();self.assertEqual(self.cosmos.records['out0001']['dispatcherCaseId'],'dispatch01')
    def test_31_cas_precommit_network_failure_never_repeats(self):
        self.ready();self.reg();self.cosmos.put_failure='before'
        self.dispatcher.resume('dispatch01');self.dispatcher.resume('dispatch01')
        self.assertEqual(self.bus.posts,1);self.assertEqual(self.cosmos.puts,1)
    def test_32_cas_lost_ack_after_success_recovers(self):
        self.ready();self.reg();self.cosmos.put_failure='after'
        self.dispatcher.resume('dispatch01')
        x=self.dispatcher.resume('dispatch01')
        self.assertEqual((self.bus.posts,self.cosmos.puts),(1,1))
        self.assertIn('REVERIFIED',x['state'])
    def test_33_cas_crash_after_remote_commit_recovers(self):
        self.ready();self.reg();self.cosmos.put_failure='crash'
        with self.assertRaises(SystemExit):self.dispatcher.resume('dispatch01')
        self.assertIn('REVERIFIED',self.dispatcher.resume('dispatch01')['state'])
        self.assertEqual((self.bus.posts,self.cosmos.puts),(1,1))
    def test_34_cas_wrong_success_status_frozen(self):
        self.ready();self.reg();self.cosmos.put_failure='wrongstatus'
        self.dispatcher.resume('dispatch01');self.assertEqual((self.bus.posts,self.cosmos.puts),(1,1))
    def test_35_missing_etag_blocks_without_extra_send(self):
        self.ready();self.reg();del self.cosmos.records['out0001']['_etag']
        self.blocked('DISPATCH_COSMOS_ETAG_MISSING',lambda:self.dispatcher.resume('dispatch01'))
        self.assertEqual((self.bus.posts,self.cosmos.puts),(1,0))
    def test_36_recovery_after_etag_restored(self):
        self.ready();self.reg();del self.cosmos.records['out0001']['_etag']
        self.blocked('DISPATCH_COSMOS_ETAG_MISSING',lambda:self.dispatcher.resume('dispatch01'))
        self.cosmos.records['out0001']['_etag']='"out0"'
        self.dispatcher.resume('dispatch01');self.assertEqual(self.bus.posts,1)
    def test_37_altered_source_saga_binding_fails(self):
        self.ready();self.reg()
        self.blob.corrupt=True
        self.blocked('BLOB_READBACK_HASH_MISMATCH',lambda:self.dispatcher.resume('dispatch01'))
    def test_38_marked_dispatched_by_other_case_blocks(self):
        self.ready();self.reg();self.cosmos.records['out0001'].update(status='DISPATCHED',dispatchedMessageId='out0001',dispatcherCaseId='other',deliveryEvidence='BROKER_SEND_ACK_ONLY')
        self.blocked('DISPATCH_PREEXISTING_MARKER_REVIEW',lambda:self.dispatcher.resume('dispatch01'))
    def test_39_completed_remote_marker_tampered_fails(self):
        self.run_once();self.cosmos.records['out0001']['dispatcherCaseId']='other'
        self.assertEqual(self.dispatcher.resume('dispatch01')['state'],'COSMOS_MARK_NOT_CONFIRMED_MANUAL_REVIEW')
    def test_40_bad_immutable_blob_field_denied(self):
        self.ready();self.reg();self.cosmos.records['out0001']['uploadId']='wrong'
        self.blocked('SAGA_COSMOS_PAIR_MISMATCH',lambda:self.dispatcher.resume('dispatch01'))
    def test_41_corrupted_fingerprint_denied(self):
        self.ready();self.reg()
        with sqlite3.connect(self.dispatch_path) as db:
            db.execute("UPDATE attempts SET fingerprint='deadbeef' WHERE case_id='dispatch01'")
        self.blocked('DISPATCH_JOURNAL_TAMPERED',lambda:self.dispatcher.resume('dispatch01'))
    def test_42_restrict_file_modes(self):
        self.assertEqual(self.dispatch_path.stat().st_mode&0o777,0o600)
        self.assertEqual((self.root/'dispatch.sqlite.lock').stat().st_mode&0o777,0o600)
    def test_43_unsafe_journal_permissions_denied(self):
        self.dispatch_path.chmod(0o644)
        self.blocked('DISPATCH_FILE_UNSAFE',lambda:DurableOutboxDispatcher(self.dispatch_path,saga=self.saga,cosmos=self.cosmos,bus=self.bus))
    def test_44_symlink_journal_denied(self):
        link=self.root/'otherlink';link.symlink_to(self.dispatch_path)
        self.blocked('DISPATCH_JOURNAL_PATH_UNSAFE',lambda:DurableOutboxDispatcher(link,saga=self.saga,cosmos=self.cosmos,bus=self.bus))
    def test_45_lock_concurrency_denied(self):
        fd=os.open(self.dispatcher.lock_path,os.O_RDWR)
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        try:self.blocked('DISPATCH_CONCURRENT_RUN_DENIED',lambda:self.dispatcher.resume('dispatch01'))
        finally:os.close(fd)
    def test_46_unapproved_queue_denied(self):
        class Other(SyntheticBus):path='/other/messages'
        self.blocked('DISPATCH_UNAPPROVED_QUEUE',lambda:DurableOutboxDispatcher(self.root/'q.db',saga=self.saga,cosmos=self.cosmos,bus=Other()))
    def test_47_wrong_cosmos_target_denied(self):
        class Other(SyntheticCosmos):host='other.documents.azure.com'
        self.blocked('DISPATCH_COSMOS_TARGET_MISMATCH',lambda:DurableOutboxDispatcher(self.root/'z.db',saga=self.saga,cosmos=Other(),bus=self.bus))
    def test_48_no_claim_a_second_case_same_source(self):
        self.ready();self.reg();self.blocked('DISPATCH_IDENTITY_ALREADY_CLAIMED',lambda:self.dispatcher.register('dispatch02','sourcecase1'))
    def test_49_retry_after_cas_pending_has_no_auto_write(self):
        self.ready();self.reg();self.cosmos.put_failure='before';self.dispatcher.resume('dispatch01')
        x=self.dispatcher.resume('dispatch01');self.assertFalse(x['cosmos_put_retry_permitted'])
    def test_50_status_never_implies_release(self):
        self.run_once();x=self.dispatcher.status('dispatch01')
        self.assertFalse(x['scan_clean']);self.assertFalse(x['azure_live_tested'])
    def test_51_verified_T129_binding_preserved(self):
        self.run_once();self.assertEqual(self.saga.verified_binding('sourcecase1')['outbox']['id'],'out0001')
    def test_52_scan_classification_does_not_release(self):
        x=classify_scan_or_dlq_observation(event={'messageId':'out0001','deliveryCount':1,'documentId':'doc0001'},expected_message_id='out0001',source='scan-results')
        self.assertFalse(x['scan_clean']);self.assertFalse(x['document_release_authorized'])
    def test_53_dlq_classification_does_not_redrive(self):
        x=classify_scan_or_dlq_observation(event={'messageId':'out0001','deliveryCount':10},expected_message_id='out0001',source='document-jobs-dlq')
        self.assertFalse(x['dlq_redrive_authorized']);self.assertIn('DLQ',x['classification'])
    def test_54_wrong_message_id_denied(self):
        self.blocked('TRIAGE_MESSAGE_ID_MISMATCH',lambda:classify_scan_or_dlq_observation(event={'messageId':'other','deliveryCount':2},expected_message_id='out0001',source='document-jobs'))
    def test_55_invalid_delivery_count_denied(self):
        self.blocked('TRIAGE_DELIVERY_COUNT_INVALID',lambda:classify_scan_or_dlq_observation(event={'messageId':'out0001','deliveryCount':True},expected_message_id='out0001',source='document-jobs'))
    def test_56_untrusted_dlq_source_denied(self):
        self.blocked('TRIAGE_SOURCE_UNTRUSTED',lambda:classify_scan_or_dlq_observation(event={'messageId':'out0001','deliveryCount':1},expected_message_id='out0001',source='unknown'))
    def test_57_max_delivery_warning(self):
        x=classify_scan_or_dlq_observation(event={'messageId':'out0001','deliveryCount':10},expected_message_id='out0001',source='document-jobs');self.assertIn('MAX_DELIVERY',x['classification'])
    def test_58_retry_budget_wrong_type(self):
        self.blocked('TRIAGE_RETRY_BUDGET_INVALID',lambda:classify_scan_or_dlq_observation(event={'messageId':'out0001','deliveryCount':1},expected_message_id='out0001',source='document-jobs',max_delivery_count=True))
    def test_59_scan_missing_doc_id_denied(self):
        self.blocked('TRIAGE_SCAN_DOCUMENT_ID_INVALID',lambda:classify_scan_or_dlq_observation(event={'messageId':'out0001','deliveryCount':1},expected_message_id='out0001',source='scan-results'))
    def test_60_valid_delivery_not_consumer_ack(self):
        x=classify_scan_or_dlq_observation(event={'messageId':'out0001','deliveryCount':0},expected_message_id='out0001',source='document-jobs');self.assertFalse(x['broker_settlement_performed'])

    def test_61_scan_approved_before_send_no_queue_send(self):
        self.ready();self.reg();self.cosmos.records['doc0001']['status']='SCAN_APPROVED'
        self.blocked('DISPATCH_DOCUMENT_NO_LONGER_PENDING_SCAN',
                     lambda:self.dispatcher.resume('dispatch01'))
        self.assertEqual(self.bus.posts,0)
    def test_62_scan_rejected_before_send_no_queue_send(self):
        self.ready();self.reg();self.cosmos.records['doc0001']['status']='SCAN_REJECTED'
        self.blocked('DISPATCH_DOCUMENT_NO_LONGER_PENDING_SCAN',
                     lambda:self.dispatcher.resume('dispatch01'))
        self.assertEqual(self.bus.posts,0)
    def test_63_pending_outbox_with_preexisting_marker_blocks(self):
        self.ready();self.reg();self.cosmos.records['out0001']['dispatchedMessageId']='out0001'
        self.blocked('DISPATCH_PREEXISTING_MARKER_REVIEW',
                     lambda:self.dispatcher.resume('dispatch01'))
        self.assertEqual(self.bus.posts,0)
    def test_64_etag_changed_before_put_blocks_mark(self):
        self.ready();self.reg();self.cosmos.put_failure='before'
        self.dispatcher.resume('dispatch01')
        self.cosmos.records['out0001']['_etag']='"updated"'
        x=self.dispatcher.resume('dispatch01')
        self.assertEqual(x['state'],'COSMOS_MARK_NOT_CONFIRMED_MANUAL_REVIEW')
        self.assertEqual(self.cosmos.puts,1)
    def test_65_no_auto_dlq_transitions(self):
        x=classify_scan_or_dlq_observation(event={'messageId':'out0001','deliveryCount':10},
                 expected_message_id='out0001',source='document-jobs-dlq')
        self.assertFalse(x['document_release_authorized'])
        self.assertFalse(x['broker_settlement_performed'])


if __name__=='__main__':unittest.main()
