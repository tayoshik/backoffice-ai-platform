"""T131 synthetic Event Grid -> Service Bus scan-result receipt tests (NO AZURE)."""
from __future__ import annotations
import copy
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from boai.azure_rest import ProtocolBlocked, Response, ServiceBusRest
from boai.blob_blocks import create_plan
from boai.intake_saga import DurableIntakeSaga
from boai.outbox_dispatch import DurableOutboxDispatcher
from boai.scan_results import DurableScanResultInbox, classify_event
from test_t129_intake_saga import FakeBlob
from test_t130_outbox_dispatch import SyntheticCosmos, SyntheticBus

NOW=datetime(2026,11,27,1,0,0,tzinfo=timezone.utc).timestamp()
TOPIC='/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/boai-rg/providers/Microsoft.EventGrid/topics/boai-scans'
ETAG='"0x111111111111111"'
EVENT_ID='aaaa0000-bb11-2222-33cc-444444dddddd'

class TaggedBlob(FakeBlob):
    def _head(self, blob_id):
        return Response(200,{'ETag':ETAG},b'') if self.visible else None

class FakeScanBus(ServiceBusRest):
    host='jobsnamespace.servicebus.windows.net'
    path='/scan-results/messages'
    def __init__(self):
        self.rest=self
        self.message=None
        self.peek_calls=0
        self.completes=0
        self.fail=None
        self.http_status=201
        self.broker={
            'MessageId':'scanmsg001','LockToken':'12345678-1111-2222-3333-123456789abc',
            'DeliveryCount':1,
            'LockedUntilUtc':format_datetime(datetime.fromtimestamp(NOW+100,timezone.utc),usegmt=True),
        }
    def call(self,service,host,method,path,*,headers=None,body=None):
        self.peek_calls+=1
        if self.http_status==204:return Response(204,{},b'')
        if self.message is None:raise ProtocolBlocked('NO_FAKE_MESSAGE')
        return Response(self.http_status,{'BrokerProperties':json.dumps(self.broker)},self.message)
    def complete(self,locked):
        self.completes+=1
        if self.fail=='after':raise ProtocolBlocked('NETWORK_UNAVAILABLE')
        if self.fail=='crash':raise SystemExit('Injected crash after broker DELETE')
        if self.fail=='wrongstatus':return Response(204,{},b'')
        return Response(200,{},b'')


class ScanInboxTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='t131-')
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.source=self.root/'source.bin'
        self.source.write_bytes(b'Synthetic T131 document only. '*17)
        self.plan=create_plan(self.source,'file0001',block_bytes=65536)
        self.blob=TaggedBlob()
        self.cosmos=SyntheticCosmos()
        self.jobs=SyntheticBus()
        self.saga=DurableIntakeSaga(self.root/'saga.sqlite',self.blob,self.cosmos)
        attrs=dict(contentSha256=self.plan['source_sha256'],blobId='file0001',blobSize=self.plan['size'],
                   uploadId=self.plan['upload_id'],storageAccount='blobacct1',blobContainer='quarantine')
        self.doc=dict(id='doc0001',partitionKey='dept001',recordType='Document',status='PENDING_SCAN',**attrs)
        self.out=dict(id='out0001',partitionKey='dept001',recordType='Outbox',status='PENDING_DISPATCH',
                      eventType='SCAN_REQUESTED',documentId='doc0001',**attrs)
        self.saga.register('sourcecase1',self.plan,'dept001',self.doc,self.out)
        self.dispatcher=DurableOutboxDispatcher(self.root/'dispatch.sqlite',saga=self.saga,
                                               cosmos=self.cosmos,bus=self.jobs)
        self.bus=FakeScanBus()
        self.inbox_path=self.root/'scan.sqlite'
        self.inbox=DurableScanResultInbox(self.inbox_path,dispatcher=self.dispatcher,bus=self.bus,
                                         expected_topic=TOPIC,now=lambda:NOW)
        self.event={
          'id':EVENT_ID,
          'subject':'storageAccounts/blobacct1/containers/quarantine/blobs/file0001',
          'eventType':'Microsoft.Security.MalwareScanningResult','dataVersion':'1.0',
          'metadataVersion':'1', 'topic':TOPIC,
          'eventTime':'2026-11-27T00:59:00.001Z',
          'data':{'correlationId':EVENT_ID,
                  'blobUri':'https://blobacct1.blob.core.windows.net/quarantine/file0001',
                  'eTag':'0x111111111111111',
                  'scanFinishedTimeUtc':'2026-11-27T00:59:00Z',
                  'scanResultType':'No threats found',
                  'scanResultDetails':{'malwareNamesFound':[],'sha256':self.plan['source_sha256']}}}
        self.bus.message=self.raw()

    def raw(self):return json.dumps(self.event,separators=(',',':'),allow_nan=False).encode()
    def run_ready(self):
        self.assertIn('REVERIFIED',self.saga.resume('sourcecase1',self.source)['state'])
        self.dispatcher.register('dispatch01','sourcecase1')
        self.assertIn('REVERIFIED',self.dispatcher.resume('dispatch01')['state'])
    def run_event(self):
        self.run_ready();return self.inbox.receive_once('dispatch01')
    def blocked(self,code,fun):
        with self.assertRaises(ProtocolBlocked) as exc:fun()
        self.assertEqual(str(exc.exception),code)
    def bad(self,code):
        self.bus.message=self.raw()
        x=self.inbox.receive_once('dispatch01')
        self.assertEqual(x['state'],'INVALID_EVENT_REVIEW_NO_SETTLEMENT')
        self.assertEqual(x['reason'],code)
        self.assertEqual(self.bus.completes,0)
        self.assertFalse(x['scan_clean'])

    def test_001_requires_verified_dispatch(self):
        self.blocked('DISPATCH_CASE_UNKNOWN',lambda:self.inbox.receive_once('dispatch01'))
    def test_002_qualified_clean_event_remains_unattested(self):
        x=self.run_event();self.assertEqual(x['classification'],'NO_THREATS_CANDIDATE');self.assertFalse(x['publisher_attested'])
    def test_003_clean_cannot_release(self):
        x=self.run_event();self.assertFalse(x['document_release_authorized']);self.assertFalse(x['scan_clean'])
    def test_004_clean_broker_settlement(self):
        x=self.run_event();self.assertEqual(x['state'],'EVIDENCE_SAVED_BROKER_SETTLED_UNATTESTED');self.assertEqual(self.bus.completes,1)
    def test_005_cosmos_document_remains_pending(self):
        self.run_event();self.assertEqual(self.cosmos.records['doc0001']['status'],'PENDING_SCAN')
    def test_006_malicious_is_candidate_not_released(self):
        self.run_ready();self.event['data']['scanResultType']='Malicious'
        self.event['data']['scanResultDetails']['malwareNamesFound']=['EICAR']
        self.bus.message=self.raw();x=self.inbox.receive_once('dispatch01')
        self.assertEqual(x['classification'],'MALICIOUS_CANDIDATE');self.assertFalse(x['scan_clean'])
    def test_007_not_scanned_classification(self):
        self.run_ready();self.event['data']['scanResultType']='Not Scanned'
        self.event['data']['scanResultDetails']={'notScannedReason':'SAM259206: synthetic limit'}
        self.bus.message=self.raw();x=self.inbox.receive_once('dispatch01');self.assertEqual(x['classification'],'NOT_SCANNED_CANDIDATE')
    def test_008_error_classification(self):
        self.run_ready();self.event['data']['scanResultType']='Error';self.event['data']['scanResultDetails']={}
        self.bus.message=self.raw();x=self.inbox.receive_once('dispatch01');self.assertEqual(x['classification'],'SCAN_ERROR_CANDIDATE')
    def test_009_empty_queue_204(self):
        self.run_ready();self.bus.http_status=204;self.assertEqual(self.inbox.receive_once('dispatch01')['state'],'NO_MESSAGE')
    def test_010_204_nonempty_denied(self):
        self.run_ready();self.bus.http_status=204
        self.bus.call=lambda *a,**k:Response(204,{},b'bad')
        self.blocked('SCAN_EMPTY_QUEUE_RESPONSE_INVALID',lambda:self.inbox.receive_once('dispatch01'))
    def test_011_wrong_topic(self):
        self.run_ready();self.event['topic']='/subscriptions/other';self.bad('SCAN_TOPIC_MISMATCH')
    def test_012_wrong_subject(self):
        self.run_ready();self.event['subject']='other';self.bad('SCAN_BLOB_IDENTITY_MISMATCH')
    def test_013_wrong_blob_uri(self):
        self.run_ready();self.event['data']['blobUri']='https://evil.test/a';self.bad('SCAN_BLOB_IDENTITY_MISMATCH')
    def test_014_blob_uri_query_denied(self):
        self.run_ready();self.event['data']['blobUri']+='?sig=secret';self.bad('SCAN_BLOB_IDENTITY_MISMATCH')
    def test_015_stale_etag_denied(self):
        self.run_ready();self.event['data']['eTag']='0x999999999999';self.bad('SCAN_BLOB_VERSION_MISMATCH')
    def test_016_missing_etag_denied(self):
        self.run_ready();del self.event['data']['eTag'];self.bad('SCAN_ETAG_INVALID')
    def test_017_changed_hash_denied(self):
        self.run_ready();self.event['data']['scanResultDetails']['sha256']='a'*64;self.bad('SCAN_SOURCE_HASH_MISMATCH')
    def test_018_missing_hash_clean_denied(self):
        self.run_ready();del self.event['data']['scanResultDetails']['sha256'];self.bad('SCAN_SOURCE_HASH_MISMATCH')
    def test_019_wrong_type_denied(self):
        self.run_ready();self.event['eventType']='Microsoft.Storage.BlobCreated';self.bad('SCAN_EVENT_TYPE_MISMATCH')
    def test_020_wrong_version_denied(self):
        self.run_ready();self.event['dataVersion']='9.0';self.bad('SCAN_SCHEMA_UNKNOWN')
    def test_021_wrong_metadata_version(self):
        self.run_ready();self.event['metadataVersion']='9';self.bad('SCAN_SCHEMA_UNKNOWN')
    def test_022_unknown_result_denied(self):
        self.run_ready();self.event['data']['scanResultType']='Clean';self.bad('SCAN_RESULT_UNKNOWN')
    def test_023_contradictory_clean_malware_names(self):
        self.run_ready();self.event['data']['scanResultDetails']['malwareNamesFound']=['virus'];self.bad('SCAN_CONTRADICTORY_CLEAN_RESULT')
    def test_024_non_list_malware_names(self):
        self.run_ready();self.event['data']['scanResultDetails']['malwareNamesFound']='EICAR';self.bad('SCAN_MALWARE_NAMES_INVALID')
    def test_025_not_scanned_without_reason(self):
        self.run_ready();self.event['data']['scanResultType']='Not Scanned'
        self.event['data']['scanResultDetails']={};self.bad('SCAN_NOT_SCANNED_REASON_MISSING')
    def test_026_expired_event_denied(self):
        self.run_ready();self.event['eventTime']='2026-11-25T00:00:00Z'
        self.event['data']['scanFinishedTimeUtc']='2026-11-25T00:00:00Z';self.bad('SCAN_EVENT_TIME_UNTRUSTED')
    def test_027_future_event_denied(self):
        self.run_ready();self.event['eventTime']='2026-11-27T02:00:00Z'
        self.event['data']['scanFinishedTimeUtc']='2026-11-27T02:00:00Z';self.bad('SCAN_EVENT_TIME_UNTRUSTED')
    def test_028_finish_after_event_denied(self):
        self.run_ready();self.event['data']['scanFinishedTimeUtc']='2026-11-27T00:59:30Z';self.bad('SCAN_EVENT_TIME_UNTRUSTED')
    def test_029_invalid_time_format(self):
        self.run_ready();self.event['eventTime']='2026-11-27T00:59:00';self.bad('SCAN_TIME_INVALID')
    def test_030_invalid_event_uuid(self):
        self.run_ready();self.event['id']='../bad';self.bad('SCAN_EVENT_ID_INVALID')
    def test_031_invalid_correlation_id(self):
        self.run_ready();self.event['data']['correlationId']=False;self.bad('SCAN_CORRELATION_INVALID')
    def test_032_missing_details(self):
        self.run_ready();del self.event['data']['scanResultDetails'];self.bad('SCAN_RESULT_DETAILS_MISSING')
    def test_033_multiple_events_rejected(self):
        self.run_ready();self.bus.message=json.dumps([self.event,self.event]).encode()
        x=self.inbox.receive_once('dispatch01');self.assertEqual(x['reason'],'SCAN_EVENT_BATCH_UNSUPPORTED')
    def test_034_single_array_event_allowed(self):
        self.run_ready();self.bus.message=json.dumps([self.event]).encode()
        self.assertEqual(self.inbox.receive_once('dispatch01')['classification'],'NO_THREATS_CANDIDATE')
    def test_035_duplicate_json_keys_rejected(self):
        self.run_ready();self.bus.message=b'{"a":1,"a":2}'
        self.assertEqual(self.inbox.receive_once('dispatch01')['reason'],'MALFORMED_RESPONSE_JSON')
    def test_036_event_over_limit_rejected(self):
        self.run_ready();self.bus.message=b'x'*64001
        self.blocked('SCAN_EVENT_TOO_LARGE',lambda:self.inbox.receive_once('dispatch01'))
    def test_037_invalid_lock_token(self):
        self.run_ready();self.bus.broker['LockToken']='../x'
        self.blocked('SCAN_LOCK_TOKEN_INVALID',lambda:self.inbox.receive_once('dispatch01'))
    def test_038_expired_lock_denied(self):
        self.run_ready();self.bus.broker['LockedUntilUtc']=format_datetime(datetime.fromtimestamp(NOW-1,timezone.utc),usegmt=True)
        self.blocked('SCAN_LOCK_EXPIRED',lambda:self.inbox.receive_once('dispatch01'))
    def test_039_delivery_count_zero_denied(self):
        self.run_ready();self.bus.broker['DeliveryCount']=0
        self.blocked('SCAN_DELIVERY_COUNT_INVALID',lambda:self.inbox.receive_once('dispatch01'))
    def test_040_delivery_count_over_budget_denied(self):
        self.run_ready();self.bus.broker['DeliveryCount']=11
        self.blocked('SCAN_DELIVERY_COUNT_INVALID',lambda:self.inbox.receive_once('dispatch01'))
    def test_041_missing_broker_properties_denied(self):
        self.run_ready();self.bus.call=lambda *a,**k:Response(201,{},self.raw())
        self.blocked('SCAN_BROKER_METADATA_MISSING',lambda:self.inbox.receive_once('dispatch01'))
    def test_042_wrong_peek_status(self):
        self.run_ready();self.bus.http_status=200
        self.blocked('SCAN_PEEK_STATUS_INVALID',lambda:self.inbox.receive_once('dispatch01'))
    def test_043_unknown_cosmos_state_blocks(self):
        self.run_ready();self.cosmos.records['doc0001']['status']='SCAN_APPROVED'
        self.blocked('SCAN_REMOTE_DISPATCH_INVALID',lambda:self.inbox.receive_once('dispatch01'))
    def test_044_stale_blob_head_missing(self):
        self.run_ready();self.blob._head=lambda name:None
        with self.assertRaises(ProtocolBlocked):self.inbox.receive_once('dispatch01')
    def test_045_duplicate_event_read_only(self):
        self.run_event();x=self.inbox.receive_once('dispatch01')
        self.assertEqual(x['state'],'DUPLICATE_EVENT_NO_AUTO_SETTLEMENT');self.assertEqual(self.bus.completes,1)
    def test_046_conflicting_event_content(self):
        self.run_event();self.event['data']['scanResultType']='Malicious'
        self.event['data']['scanResultDetails']['malwareNamesFound']=['EICAR'];self.bus.message=self.raw()
        self.assertEqual(self.inbox.receive_once('dispatch01')['state'],'CONFLICTING_EVENT_REVIEW_NO_SETTLEMENT')
    def test_047_different_event_same_case(self):
        self.run_event();self.event['id']='ffffffff-bb11-2222-33cc-444444dddddd'
        self.bus.message=self.raw();self.assertEqual(self.inbox.receive_once('dispatch01')['state'],'CONFLICTING_CASE_OR_MESSAGE_REVIEW_NO_SETTLEMENT')
    def test_048_lost_settlement_ack(self):
        self.run_ready();self.bus.fail='after'
        x=self.inbox.receive_once('dispatch01');self.assertEqual(x['state'],'SETTLEMENT_UNKNOWN_NO_AUTO_RETRY')
        self.assertEqual(self.inbox.status('dispatch01')['state'],'SETTLEMENT_INTENT')
    def test_049_lost_ack_repeated_no_second_complete(self):
        self.run_ready();self.bus.fail='after'
        self.inbox.receive_once('dispatch01');self.bus.fail=None
        self.assertEqual(self.inbox.receive_once('dispatch01')['state'],'DUPLICATE_EVENT_NO_AUTO_SETTLEMENT')
        self.assertEqual(self.bus.completes,1)
    def test_050_crash_after_complete_no_replay(self):
        self.run_ready();self.bus.fail='crash'
        with self.assertRaises(SystemExit):self.inbox.receive_once('dispatch01')
        self.assertEqual(self.inbox.status('dispatch01')['state'],'SETTLEMENT_INTENT')
        self.inbox.receive_once('dispatch01');self.assertEqual(self.bus.completes,1)
    def test_051_wrong_settlement_status_unknown(self):
        self.run_ready();self.bus.fail='wrongstatus';x=self.inbox.receive_once('dispatch01')
        self.assertEqual(x['state'],'SETTLEMENT_UNKNOWN_NO_AUTO_RETRY')
    def test_052_status_no_evidence(self):
        self.assertEqual(self.inbox.status('dispatch01')['state'],'NO_SAVED_EVIDENCE')
    def test_053_journal_0600(self):
        self.assertEqual(self.inbox_path.stat().st_mode&0o777,0o600)
    def test_054_invalid_queue_rejected(self):
        self.bus.path='/document-jobs/messages'
        self.blocked('SCAN_QUEUE_UNAPPROVED',lambda:DurableScanResultInbox(self.root/'bad.sqlite',
            dispatcher=self.dispatcher,bus=self.bus,expected_topic=TOPIC))
    def test_055_wrong_topic_config_rejected(self):
        self.blocked('SCAN_TOPIC_CONFIG_INVALID',lambda:DurableScanResultInbox(self.root/'bad.sqlite',
            dispatcher=self.dispatcher,bus=self.bus,expected_topic='not-a-topic'))
    def test_056_symlink_db_denied(self):
        p=self.root/'symlink.db';p.symlink_to(self.inbox_path)
        self.blocked('SCAN_JOURNAL_PATH_UNSAFE',lambda:DurableScanResultInbox(p,dispatcher=self.dispatcher,
            bus=self.bus,expected_topic=TOPIC))
    def test_057_unsafe_db_mode_rejected(self):
        self.inbox_path.chmod(0o644)
        self.blocked('SCAN_JOURNAL_UNSAFE',lambda:self.inbox.status('dispatch01'))
    def test_058_state_tamper_rejected(self):
        self.run_event()
        with sqlite3.connect(self.inbox_path) as db:
            db.execute("UPDATE inbox SET state='APPROVED'")
        self.blocked('SCAN_JOURNAL_TAMPERED',lambda:self.inbox.status('dispatch01'))
    def test_059_no_event_raw_contents_in_db(self):
        self.run_event();db=self.inbox_path.read_bytes();self.assertNotIn(b'blobUri',db)
        self.assertNotIn(b'No threats found',db)
    def test_060_restarted_journal_state(self):
        self.run_event();other=DurableScanResultInbox(self.inbox_path,dispatcher=self.dispatcher,
                  bus=self.bus,expected_topic=TOPIC,now=lambda:NOW)
        self.assertEqual(other.status('dispatch01')['state'],'SETTLED_EVIDENCE_UNATTESTED')
    def test_061_blob_tamper_prevents_intake(self):
        self.run_ready();self.blob.corrupt=True
        self.blocked('BLOB_READBACK_HASH_MISMATCH',lambda:self.inbox.receive_once('dispatch01'))
        self.assertEqual(self.bus.completes,0)
    def test_062_cosmos_tamper_prevents_intake(self):
        self.run_ready();self.cosmos.records['out0001']['contentSha256']='0'*64
        self.blocked('DISPATCH_COSMOS_BINDING_MISMATCH',lambda:self.inbox.receive_once('dispatch01'))
    def test_063_does_not_call_cosmos_put(self):
        self.run_event();self.assertEqual(self.cosmos.puts,1)
    def test_064_no_release_for_error(self):
        self.run_ready();self.event['data']['scanResultType']='Error';self.event['data']['scanResultDetails']={}
        self.bus.message=self.raw();self.assertFalse(self.inbox.receive_once('dispatch01')['document_release_authorized'])
    def test_065_no_cloud_without_credentials(self):
        self.run_event();from boai.azure_rest import azure_readiness
        self.assertEqual(azure_readiness()['release'],'NO_GO')

if __name__=='__main__':unittest.main()
