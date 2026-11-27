"""No-Azure T129 saga fault injection, restart, orphan observation and REST guards."""
import copy
import hashlib
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest

from boai.azure_rest import AzureRest, CosmosRest, ProtocolBlocked, Response, azure_readiness
from boai.blob_blocks import create_plan
from boai.intake_saga import DurableIntakeSaga


class FakeBlob:
    host = 'blobacct1.blob.core.windows.net'
    container = 'quarantine'

    def __init__(self):
        self.visible = False
        self.corrupt = False
        self.resume_calls = 0
        self.read_calls = 0
        self.fail_stage = None

    def resume_upload(self, source, plan):
        self.resume_calls += 1
        if self.fail_stage:
            raise ProtocolBlocked(self.fail_stage)
        if hashlib.sha256(Path(source).read_bytes()).hexdigest() != plan['source_sha256']:
            raise ProtocolBlocked('BLOB_SOURCE_CHANGED')
        old = self.visible
        self.visible = True
        return {'state': ('ALREADY_COMMITTED_READBACK_VERIFIED_OFFLINE_PROTOCOL' if old
                          else 'READBACK_SHA256_VERIFIED_OFFLINE_PROTOCOL'),
                'blob_id': plan['blob_id'], 'size': plan['size'],
                'source_sha256': plan['source_sha256']}

    def _head(self, blob_id):
        return {'blob': blob_id} if self.visible else None

    def _verify_readback(self, blob_id, plan, head):
        self.read_calls += 1
        if not self.visible:
            raise ProtocolBlocked('BLOB_NOT_COMMITTED')
        if self.corrupt:
            raise ProtocolBlocked('BLOB_READBACK_HASH_MISMATCH')
        return {'blob_id': blob_id, 'size': plan['size'],
                'source_sha256': plan['source_sha256']}


class FakeCosmos:
    host = 'cosmosacct.documents.azure.com'
    path = '/dbs/backoffice/colls/document-outbox/docs'

    def __init__(self):
        self.records = {}
        self.posts = 0
        self.reads = 0
        self.failure = None
        self.atomic_result = {'state': 'COMMITTED_CONFIRMED_OFFLINE_PROTOCOL'}

    def atomic_document_outbox(self, *, partition_key, document, outbox):
        self.posts += 1
        if self.failure == 'before':
            raise ProtocolBlocked('NETWORK_UNAVAILABLE')
        self.records[document['id']] = copy.deepcopy(document)
        self.records[outbox['id']] = copy.deepcopy(outbox)
        if self.failure == 'after':
            raise ProtocolBlocked('NETWORK_UNAVAILABLE')
        if self.failure == 'crash':
            raise SystemExit('simulated crash after Cosmos POST')
        return self.atomic_result

    def get_optional_metadata(self, *, partition_key, doc_id):
        self.reads += 1
        result = self.records.get(doc_id)
        return copy.deepcopy(result) if result is not None else None


class SagaTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory(prefix='t129-saga-')
        self.root = Path(self.dir.name)
        self.source = self.root / 'document.bin'
        self.source.write_bytes(b'T129 synthetic restricted local data' * 37)
        self.plan = create_plan(self.source, 'file0001', block_bytes=65536)
        self.blob, self.cosmos = FakeBlob(), FakeCosmos()
        self.db = self.root/'saga.db'
        self.saga = DurableIntakeSaga(self.db, self.blob, self.cosmos)
        binding = {'contentSha256': self.plan['source_sha256'],
                   'blobId': self.plan['blob_id'], 'blobSize': self.plan['size'],
                   'uploadId': self.plan['upload_id'], 'storageAccount': 'blobacct1',
                   'blobContainer': 'quarantine'}
        self.doc = dict(id='doc0001', partitionKey='dept001', recordType='Document',
                        status='PENDING_SCAN', **binding)
        self.out = dict(id='event0001', partitionKey='dept001', recordType='Outbox',
                        status='PENDING_DISPATCH', eventType='SCAN_REQUESTED',
                        documentId='doc0001', **binding)

    def tearDown(self):
        self.dir.cleanup()

    def reg(self, **overrides):
        return self.saga.register('case0001', overrides.get('plan', self.plan),
                                  overrides.get('partition_key', 'dept001'),
                                  overrides.get('doc', self.doc), overrides.get('out', self.out))

    def resume(self):
        return self.saga.resume('case0001', self.source)

    def assertBlocked(self, code, func):
        with self.assertRaises(ProtocolBlocked) as ctx:
            func()
        self.assertEqual(str(ctx.exception), code)

    def test_01_first_register_creates_durable_record(self):
        x = self.reg()
        self.assertEqual(x['state'], 'REGISTERED')
        self.assertTrue(x['new'])
        self.assertEqual(self.saga.status('case0001')['revision'], 0)

    def test_02_register_same_binding_idempotent(self):
        self.reg()
        x = self.reg()
        self.assertFalse(x['new'])
        self.assertEqual(x['state'], 'REGISTERED')

    def test_03_journal_mode_0600(self):
        self.assertEqual(self.db.stat().st_mode & 0o777, 0o600)
        self.assertEqual((self.root/'saga.db.lock').stat().st_mode & 0o777, 0o600)

    def test_04_rebind_case_denied(self):
        self.reg()
        changed = dict(self.doc, note='different-identity')
        self.assertBlocked('SAGA_CASE_REBIND_DENIED', lambda: self.reg(doc=changed))

    def test_05_missing_case_fails_closed(self):
        self.assertBlocked('SAGA_CASE_UNKNOWN', lambda: self.saga.resume('case0001', self.source))

    def test_06_invalid_case_identifier(self):
        self.assertBlocked('SAGA_CASE_ID_INVALID',
                           lambda: self.saga.register('../bad',self.plan,'dept001',self.doc,self.out))

    def test_07_wrong_blob_id_blocked_before_any_remote_call(self):
        self.assertBlocked('SAGA_BLOB_COSMOS_BINDING_MISMATCH',
                           lambda: self.reg(doc=dict(self.doc, blobId='file99')))
        self.assertEqual(self.cosmos.posts, 0)

    def test_08_wrong_blob_hash_blocked(self):
        self.assertBlocked('COSMOS_CONTENT_BINDING_INVALID',
                           lambda: self.reg(out=dict(self.out, contentSha256='a'*64)))

    def test_09_wrong_blob_size_blocked(self):
        self.assertBlocked('SAGA_BLOB_COSMOS_BINDING_MISMATCH',
                           lambda: self.reg(doc=dict(self.doc, blobSize=2)))

    def test_10_bool_blob_size_denied_not_int(self):
        self.assertBlocked('SAGA_BLOB_COSMOS_BINDING_MISMATCH',
                           lambda: self.reg(out=dict(self.out, blobSize=True)))

    def test_11_wrong_upload_id_blocked(self):
        self.assertBlocked('SAGA_BLOB_COSMOS_BINDING_MISMATCH',
                           lambda: self.reg(doc=dict(self.doc,uploadId='a'*64)))

    def test_12_wrong_blob_account_blocked(self):
        self.assertBlocked('SAGA_BLOB_COSMOS_BINDING_MISMATCH',
                           lambda: self.reg(doc=dict(self.doc,storageAccount='otheracct')))

    def test_13_wrong_container_blocked(self):
        self.assertBlocked('SAGA_BLOB_COSMOS_BINDING_MISMATCH',
                           lambda: self.reg(out=dict(self.out,blobContainer='processed')))

    def test_14_cross_partition_blocked(self):
        self.assertBlocked('PARTITION_KEY_MISMATCH',
                           lambda: self.reg(out=dict(self.out,partitionKey='dept002')))

    def test_15_scan_approved_input_blocked(self):
        self.assertBlocked('COSMOS_BATCH_UNSAFE_INITIAL_STATE',
                           lambda: self.reg(doc=dict(self.doc,status='SCAN_APPROVED')))

    def test_16_invalid_outbox_reference_blocked(self):
        self.assertBlocked('COSMOS_OUTBOX_REFERENCE_INVALID',
                           lambda: self.reg(out=dict(self.out,documentId='doc9999')))

    def test_17_standard_flow_no_delete_and_one_cosmos_post(self):
        self.reg()
        x = self.resume()
        self.assertEqual(x['state'],'BLOB_AND_COSMOS_REVERIFIED_OFFLINE_ONLY')
        self.assertEqual(self.cosmos.posts,1)
        self.assertEqual(self.blob.resume_calls,1)
        self.assertEqual(self.saga.status('case0001')['journal_state'],'COMMITTED_VERIFIED')
        self.assertFalse(x['scan_clean'])

    def test_18_completed_reexecution_rechecks_without_post(self):
        self.reg()
        self.resume()
        x=self.resume()
        self.assertEqual(x['cosmos_posts'],0)
        self.assertEqual(self.cosmos.posts,1)
        self.assertEqual(self.blob.resume_calls,1)

    def test_19_restart_after_success_is_read_only(self):
        self.reg();self.resume()
        restarted = DurableIntakeSaga(self.db, self.blob, self.cosmos)
        x=restarted.resume('case0001', self.source)
        self.assertEqual(x['state'],'BLOB_AND_COSMOS_REVERIFIED_OFFLINE_ONLY')
        self.assertEqual(self.cosmos.posts,1)

    def test_20_blob_stage_failure_preserves_inflight(self):
        self.reg(); self.blob.fail_stage='BLOB_COMMIT_OUTCOME_UNKNOWN_RECONCILE_REQUIRED'
        self.assertBlocked('BLOB_COMMIT_OUTCOME_UNKNOWN_RECONCILE_REQUIRED',self.resume)
        self.assertEqual(self.saga.status('case0001')['journal_state'],'BLOB_IN_FLIGHT')
        self.assertEqual(self.cosmos.posts,0)

    def test_21_blob_crash_then_resume(self):
        self.reg(); self.blob.fail_stage='NETWORK_UNAVAILABLE'
        self.assertBlocked('NETWORK_UNAVAILABLE',self.resume)
        self.blob.fail_stage=None
        result=self.resume()
        self.assertEqual(result['state'],'BLOB_AND_COSMOS_REVERIFIED_OFFLINE_ONLY')
        self.assertEqual(self.cosmos.posts,1)

    def test_22_mutated_source_fails_before_cosmos(self):
        self.reg()
        self.source.write_bytes(self.source.read_bytes()+b'bad')
        self.assertBlocked('BLOB_SOURCE_CHANGED',self.resume)
        self.assertEqual(self.cosmos.posts,0)

    def test_23_ambiguous_post_before_delivery_never_auto_retries(self):
        self.reg();self.cosmos.failure='before'
        x=self.resume()
        self.assertEqual(x['state'],'COSMOS_OUTCOME_UNKNOWN_NO_AUTO_RETRY')
        self.assertEqual(self.cosmos.posts,1)
        x=self.resume()
        self.assertEqual(x['reason'],'SAGA_COSMOS_PAIR_NOT_VISIBLE')
        self.assertEqual(self.cosmos.posts,1)
        self.assertEqual(self.saga.status('case0001')['journal_state'],'COSMOS_ATTEMPTED')

    def test_24_lost_ack_after_success_reconciles(self):
        self.reg();self.cosmos.failure='after'
        self.assertEqual(self.resume()['state'],'COSMOS_OUTCOME_UNKNOWN_NO_AUTO_RETRY')
        x=self.resume()
        self.assertEqual(x['state'],'BLOB_AND_COSMOS_REVERIFIED_OFFLINE_ONLY')
        self.assertEqual(self.cosmos.posts,1)

    def test_25_process_crash_after_post_remains_at_most_once(self):
        self.reg();self.cosmos.failure='crash'
        with self.assertRaises(SystemExit): self.resume()
        self.assertEqual(self.saga.status('case0001')['journal_state'],'COSMOS_ATTEMPTED')
        new=DurableIntakeSaga(self.db,self.blob,self.cosmos)
        self.assertEqual(new.resume('case0001',self.source)['state'],'BLOB_AND_COSMOS_REVERIFIED_OFFLINE_ONLY')
        self.assertEqual(self.cosmos.posts,1)

    def test_26_crash_before_post_is_conservatively_not_retried(self):
        self.reg()
        self.blob.visible=True
        with self.saga._db() as db:
            self.saga._transition(db,'case0001','REGISTERED','COSMOS_ATTEMPTED')
        x=self.resume()
        self.assertEqual(x['reason'],'SAGA_COSMOS_PAIR_NOT_VISIBLE')
        self.assertEqual(self.cosmos.posts,0)

    def test_27_remote_doc_only_refused(self):
        self.reg();self.blob.visible=True
        self.cosmos.records[self.doc['id']]=self.doc
        self.assertEqual(self.saga.inspect('case0001')['classification'],
                         'INCONSISTENT_OR_UNVERIFIED_MANUAL_REVIEW')

    def test_28_remote_outbox_only_refused(self):
        self.reg();self.blob.visible=True
        self.cosmos.records[self.out['id']]=self.out
        self.assertEqual(self.saga.inspect('case0001')['cosmos_evidence'], 'SAGA_COSMOS_PARTIAL_PAIR')

    def test_29_blob_orphan_candidate_non_deletable(self):
        self.reg();self.blob.visible=True
        x=self.saga.inspect('case0001')
        self.assertEqual(x['classification'],'BLOB_ONLY_ORPHAN_CANDIDATE_NOT_PROVEN')
        self.assertFalse(x['deletion_authorized'])
        self.assertEqual(x['blob_deletes'],0)
        self.assertEqual(self.cosmos.posts,0)

    def test_30_orphan_with_wrong_hash_not_classified_safe(self):
        self.reg();self.blob.visible=True;self.blob.corrupt=True
        x=self.saga.inspect('case0001')
        self.assertEqual(x['classification'],'INCONSISTENT_OR_UNVERIFIED_MANUAL_REVIEW')

    def test_31_unverified_blob_does_not_post_cosmos(self):
        self.reg();self.blob.visible=True;self.blob.corrupt=True
        self.assertBlocked('BLOB_READBACK_HASH_MISMATCH',self.resume)
        self.assertEqual(self.cosmos.posts,0)

    def test_32_tampered_outbox_hash_cannot_complete(self):
        self.reg();self.resume()
        self.cosmos.records[self.out['id']]['contentSha256']='b'*64
        x=self.resume()
        self.assertEqual(x['state'],'MANUAL_REVIEW_OR_RECHECK')
        self.assertEqual(x['reason'],'SAGA_COSMOS_PAIR_MISMATCH')
        self.assertEqual(self.saga.status('case0001')['journal_state'],'REVIEW_REQUIRED')
        self.assertEqual(self.cosmos.posts,1)

    def test_33_wrong_blob_ref_in_stored_document_rejected(self):
        self.reg();self.resume()
        self.cosmos.records[self.doc['id']]['blobId']='other'
        self.assertEqual(self.resume()['reason'],'SAGA_COSMOS_PAIR_MISMATCH')

    def test_34_unexpected_scan_status_denied(self):
        self.reg();self.resume()
        self.cosmos.records[self.doc['id']]['status']='CLEAN_ALREADY'
        self.assertEqual(self.resume()['reason'],'SAGA_COSMOS_STATE_UNEXPECTED')

    def test_35_legitimate_scan_progress_still_not_scan_proof(self):
        self.reg();self.resume()
        self.cosmos.records[self.doc['id']]['status']='SCAN_APPROVED'
        self.cosmos.records[self.out['id']]['status']='DISPATCHED'
        self.assertFalse(self.resume()['scan_clean'])

    def test_36_review_state_can_be_read_reconciled(self):
        self.reg();self.resume()
        self.cosmos.records[self.out['id']]['blobId']='wrong'
        self.resume()
        self.cosmos.records[self.out['id']]['blobId']=self.plan['blob_id']
        self.assertEqual(self.resume()['state'],'BLOB_AND_COSMOS_REVERIFIED_OFFLINE_ONLY')
        self.assertEqual(self.cosmos.posts,1)

    def test_37_remote_blob_disappears_after_completed(self):
        self.reg();self.resume();self.blob.visible=False
        self.assertEqual(self.resume()['reason'],'SAGA_BLOB_NOT_VISIBLE')
        self.assertEqual(self.saga.status('case0001')['journal_state'],'REVIEW_REQUIRED')

    def test_38_journal_binding_tamper_detected(self):
        self.reg()
        with sqlite3.connect(self.db) as db:
            db.execute('UPDATE cases SET binding=? WHERE case_id=?',('{}','case0001'))
        self.assertBlocked('SAGA_JOURNAL_CORRUPT',lambda:self.saga.status('case0001'))

    def test_39_journal_state_tamper_detected(self):
        self.reg()
        with sqlite3.connect(self.db) as db:
            db.execute('UPDATE cases SET state=? WHERE case_id=?',('SCAN_APPROVED','case0001'))
        self.assertBlocked('SAGA_JOURNAL_CORRUPT',lambda:self.saga.status('case0001'))

    def test_40_symlink_db_refused(self):
        target = self.root/'target.db';target.write_bytes(b'private')
        link = self.root/'malicious.db';link.symlink_to(target)
        self.assertBlocked('SAGA_JOURNAL_PATH_UNSAFE',
                           lambda: DurableIntakeSaga(link,self.blob,self.cosmos))

    def test_41_insecure_existing_db_file_denied(self):
        path=self.root/'insecure.db';path.write_bytes(b'');path.chmod(0o644)
        self.assertBlocked('SAGA_JOURNAL_PERMISSIONS_UNSAFE',
                           lambda:DurableIntakeSaga(path,self.blob,self.cosmos))

    def test_42_concurrent_lock_refused(self):
        self.reg()
        with self.saga._locked():
            self.assertBlocked('SAGA_CONCURRENT_RUN_DENIED',self.resume)
        self.assertEqual(self.cosmos.posts,0)

    def test_43_inspection_is_read_only(self):
        self.reg();self.blob.visible=True
        self.saga.inspect('case0001')
        self.assertEqual(self.cosmos.posts,0)
        self.assertEqual(self.blob.resume_calls,0)
        self.assertEqual(self.saga.status('case0001')['journal_state'],'REGISTERED')

    def test_44_status_is_not_proof_of_remote_commit(self):
        self.reg();self.resume()
        self.assertFalse(self.saga.status('case0001')['remote_reverified'])
        self.assertFalse(self.saga.status('case0001')['production_ready'])

    def test_45_different_case_cannot_rebind_same_identity(self):
        self.reg()
        self.assertBlocked('SAGA_RESOURCE_ALREADY_CLAIMED',
            lambda: self.saga.register('case0002', self.plan, 'dept001', self.doc, self.out))
        self.assertEqual(self.cosmos.posts,0)

    def test_55_other_case_with_distinct_blob_but_same_cosmos_id_denied(self):
        self.reg()
        other = create_plan(self.source,'file0002',block_bytes=65536)
        metadata={'blobId':'file0002','uploadId':other['upload_id']}
        changed_doc=dict(self.doc, **metadata)
        changed_out=dict(self.out, **metadata)
        self.assertBlocked('SAGA_RESOURCE_ALREADY_CLAIMED',
            lambda:self.saga.register('case0002',other,'dept001',changed_doc,changed_out))

    def test_56_cross_type_cosmos_id_collision_denied(self):
        self.reg()
        other = create_plan(self.source,'file0002',block_bytes=65536)
        metadata={'blobId':'file0002','uploadId':other['upload_id']}
        changed_doc=dict(self.doc, **metadata, id='event0001')
        changed_out=dict(self.out, **metadata, id='event0002', documentId='event0001')
        self.assertBlocked('SAGA_RESOURCE_ALREADY_CLAIMED',
            lambda:self.saga.register('case0002',other,'dept001',changed_doc,changed_out))

    def test_57_claims_transaction_rolls_back_on_conflict(self):
        self.reg()
        other = create_plan(self.source,'file0002',block_bytes=65536)
        metadata={'blobId':'file0002','uploadId':other['upload_id']}
        self.assertBlocked('SAGA_RESOURCE_ALREADY_CLAIMED',
            lambda: self.saga.register('case0002',other,'dept001',
                 dict(self.doc,**metadata),dict(self.out,**metadata)))
        with sqlite3.connect(self.db) as db:
            self.assertIsNone(db.execute('SELECT case_id FROM case_claims WHERE resource_key LIKE ?',
                                         ('%/file0002',)).fetchone())
            self.assertIsNone(db.execute('SELECT case_id FROM cases WHERE case_id=?',
                                         ('case0002',)).fetchone())

    def test_46_reconcile_missing_pair_never_mislabels_scan_clean(self):
        self.reg();self.cosmos.failure='before'
        self.resume();x=self.resume()
        self.assertNotIn('scan_clean',x)
        self.assertFalse(self.saga.inspect('case0001')['deletion_authorized'])


class OptionalReadTests(unittest.TestCase):
    class Token:
        def token(self, resource):
            if resource!='cosmos': raise AssertionError(resource)
            return 'synthetic'

    def setUp(self):
        self.status=404
        self.body=b''
        self.calls=[]
        def responder(method,url,headers,body):
            self.calls.append((method,url))
            return Response(self.status,{},self.body)
        self.rest=AzureRest(self.Token(),responder)
        self.cosmos=CosmosRest(self.rest,'cosmosacct','backoffice','document-outbox')

    def test_47_optional_404_returns_none(self):
        self.assertIsNone(self.cosmos.get_optional_metadata(partition_key='dept001',doc_id='doc001'))
        self.assertEqual(len(self.calls),1)

    def test_48_normal_get_still_fails_on_404(self):
        with self.assertRaises(ProtocolBlocked) as e:
            self.cosmos.get_metadata(partition_key='dept001',doc_id='doc001')
        self.assertEqual(str(e.exception),'REMOTE_HTTP_REJECTED')

    def test_49_mutating_request_cannot_opt_in_to_404(self):
        with self.assertRaises(ProtocolBlocked) as e:
            self.rest.call('cosmos','cosmosacct.documents.azure.com','POST',
                           '/dbs/backoffice/colls/document-outbox/docs',allow_missing=True)
        self.assertEqual(str(e.exception),'MISSING_STATUS_OVERRIDE_DENIED')
        self.assertEqual(self.calls,[])

    def test_50_optional_read_500_fails_closed(self):
        self.status=500
        with self.assertRaises(ProtocolBlocked) as e:
            self.cosmos.get_optional_metadata(partition_key='dept001',doc_id='doc001')
        self.assertEqual(str(e.exception),'REMOTE_HTTP_REJECTED')

    def test_51_optional_read_malformed_data_fails(self):
        self.status=200; self.body=b'{}'
        with self.assertRaises(ProtocolBlocked) as e:
            self.cosmos.get_optional_metadata(partition_key='dept001',doc_id='doc001')
        self.assertEqual(str(e.exception),'COSMOS_OPTIONAL_READ_MISMATCH')

    def test_52_optional_read_valid_item(self):
        self.status=200
        self.body=b'{"id":"doc001","partitionKey":"dept001"}'
        x=self.cosmos.get_optional_metadata(partition_key='dept001',doc_id='doc001')
        self.assertEqual(x['id'],'doc001')

    def test_53_optional_read_duplicate_json_fields_rejected(self):
        self.status=200
        self.body=b'{"id":"doc001","id":"doc002","partitionKey":"dept001"}'
        with self.assertRaises(ProtocolBlocked) as e:
            self.cosmos.get_optional_metadata(partition_key='dept001',doc_id='doc001')
        self.assertEqual(str(e.exception),'MALFORMED_RESPONSE_JSON')

    def test_54_release_not_upgraded(self):
        self.assertEqual(azure_readiness()['release'],'NO_GO')
        self.assertEqual(azure_readiness()['azure_live_calls'],'NOT_EXECUTED')


if __name__=='__main__':
    unittest.main()
