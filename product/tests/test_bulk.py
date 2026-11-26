"""T117 synthetic, loopback-only, stdlib bulk-upload safety and durability tests."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from boai import core,bulk

class BulkTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)/'app.sqlite3'
        self.db=core.connect(self.path);core.initialize(self.db)
        self.bid=bulk.create_batch(self.db,'ACT-02')['batch_id']
    def tearDown(self):
        self.db.close();self.tmp.cleanup()
    def add(self, idx=0, actor='ACT-02', batch=None, content=None):
        return bulk.stage_item(self.db,actor,batch or self.bid,f'key-{idx}',f'f{idx}.txt',content or f'unique content {idx}')
    def drain(self,n=100):
        for _ in range(n):
            ingest=bulk.process_ingest_once(self.db)
            worker=core.process_once(self.db)
            if ingest=='IDLE' and worker=='IDLE':break

    def test_01_batch_persists_on_restart(self):
        self.add(1)
        self.db.close();self.db=core.connect(self.path);core.initialize(self.db)
        self.assertEqual(bulk.batch_status(self.db,'ACT-02',self.bid)['counts']['received'],1)
        self.drain()
        self.assertEqual(bulk.batch_status(self.db,'ACT-02',self.bid)['counts']['processed'],1)

    def test_02_1000_sequential_documents_eventually_processed(self):
        for i in range(1000):self.add(i)
        self.assertEqual(bulk.seal_batch(self.db,'ACT-02',self.bid)['state'],'PROCESSING')
        self.drain(1002)
        s=bulk.batch_status(self.db,'ACT-02',self.bid)
        self.assertEqual(s['state'],'COMPLETED')
        self.assertEqual(s['counts']['received'],1000)
        self.assertEqual(s['counts']['processed'],1000)
        self.assertEqual(self.db.execute("SELECT count(*) FROM jobs WHERE status='DONE'").fetchone()[0],1000)

    def test_03_idempotent_replay_before_import(self):
        x=self.add(1);y=self.add(1)
        self.assertEqual(x['item_id'],y['item_id'])
        self.assertTrue(y['idempotent_replay'])
        self.assertEqual(bulk.batch_status(self.db,'ACT-02',self.bid)['counts']['received'],1)

    def test_04_idempotent_replay_after_import(self):
        x=self.add(1);self.drain();y=self.add(1)
        self.assertEqual(x['item_id'],y['item_id'])
        self.assertEqual(y['state'],'IMPORTED')
        self.assertEqual(self.db.execute('SELECT count(*) FROM documents').fetchone()[0],1)

    def test_05_key_conflict_rejected(self):
        self.add(1)
        with self.assertRaises(core.AppError) as ex:self.add(1,content='changed content')
        self.assertEqual(ex.exception.code,'IDEMPOTENCY_KEY_CONFLICT')

    def test_06_sealed_batch_rejects_new_items_but_allows_replay(self):
        self.add(1);bulk.seal_batch(self.db,'ACT-02',self.bid)
        with self.assertRaises(core.AppError) as ex:self.add(2)
        self.assertEqual(ex.exception.code,'BATCH_ALREADY_SEALED')
        self.assertTrue(self.add(1)['idempotent_replay'])

    def test_07_paused_worker_and_backpressure(self):
        with patch.object(bulk,'MAX_PENDING_ITEMS',2):
            self.add(1);self.add(2)
            with self.assertRaises(core.AppError) as ex:self.add(3)
            self.assertEqual(ex.exception.status,429)
            self.drain(1)
            self.add(3)

    def test_08_no_cross_department_batch_status(self):
        self.add(1)
        for who in ('ACT-05','ACT-06'):
            with self.assertRaises(core.AppError) as ex:bulk.batch_status(self.db,who,self.bid)
            self.assertEqual(ex.exception.status,404)

    def test_09_same_department_unrelated_viewer_cannot_read_batch(self):
        with self.assertRaises(core.AppError) as ex:bulk.batch_status(self.db,'ACT-01',self.bid)
        self.assertEqual(ex.exception.status,404)

    def test_10_same_department_manager_can_monitor(self):
        self.add(1)
        self.assertEqual(bulk.batch_status(self.db,'ACT-03',self.bid)['counts']['received'],1)
        self.assertEqual(len(bulk.list_batches(self.db,'ACT-03')),1)

    def test_11_only_owner_can_upload_or_seal(self):
        for method in (lambda:bulk.stage_item(self.db,'ACT-03',self.bid,'key-x','x.txt','abc'),
                       lambda:bulk.seal_batch(self.db,'ACT-03',self.bid)):
            with self.assertRaises(core.AppError) as ex:method()
            self.assertEqual(ex.exception.status,404)

    def test_12_viewer_cannot_create_or_stage(self):
        with self.assertRaises(core.AppError) as ex:bulk.create_batch(self.db,'ACT-01')
        self.assertEqual(ex.exception.status,403)
        with self.assertRaises(core.AppError) as ex:bulk.stage_item(self.db,'ACT-01',self.bid,'x','x.txt','abc')
        self.assertEqual(ex.exception.status,403)

    def test_13_duplicates_consume_one_document_only(self):
        self.add(1,content='same content')
        self.add(2,content='same content')
        bulk.seal_batch(self.db,'ACT-02',self.bid);self.drain()
        s=bulk.batch_status(self.db,'ACT-02',self.bid)
        self.assertEqual(s['state'],'COMPLETED_WITH_ISSUES')
        self.assertEqual(s['counts']['duplicate'],1)
        self.assertEqual(self.db.execute('SELECT count(*) FROM documents').fetchone()[0],1)

    def test_14_existing_single_document_dup_is_not_overwritten(self):
        core.upload(self.db,'ACT-02','old.txt','same')
        self.add(1,content='same');self.drain()
        self.assertEqual(bulk.batch_status(self.db,'ACT-02',self.bid)['counts']['duplicate'],1)
        self.assertEqual(self.db.execute('SELECT count(*) FROM documents').fetchone()[0],1)

    def test_15_lease_fencing_prevents_old_worker_commit(self):
        self.add(1)
        a=bulk.claim_item(self.db,now=1000,lease_seconds=2)
        b=bulk.claim_item(self.db,now=1003,lease_seconds=30)
        self.assertNotEqual(a['lease_token'],b['lease_token'])
        self.assertEqual(bulk.settle_item(self.db,a,now=1004),'STALE_LEASE_REJECTED')
        self.assertEqual(bulk.settle_item(self.db,b,now=1004),'IMPORTED')
        self.assertEqual(self.db.execute('SELECT count(*) FROM documents').fetchone()[0],1)

    def test_16_crash_before_settlement_recovers_after_lease(self):
        self.add(1)
        bulk.claim_item(self.db,now=1000,lease_seconds=2)
        self.db.close();self.db=core.connect(self.path)
        b=bulk.claim_item(self.db,now=1003)
        self.assertEqual(bulk.settle_item(self.db,b,now=1004),'IMPORTED')

    def test_17_transactional_import_rolls_back_when_insert_fails(self):
        self.add(1)
        claim=bulk.claim_item(self.db)
        with self.assertRaises(Exception):
            with patch.object(core,'audit',side_effect=RuntimeError('simulate crash before commit')):
                bulk.settle_item(self.db,claim)
        self.assertEqual(self.db.execute('SELECT count(*) FROM documents').fetchone()[0],0)
        self.assertEqual(self.db.execute('SELECT count(*) FROM jobs').fetchone()[0],0)
        self.assertEqual(self.db.execute('SELECT state FROM batch_items').fetchone()[0],'LEASED')
        retry=bulk.claim_item(self.db,now=claim['lease_until']+1)
        self.assertEqual(bulk.settle_item(self.db,retry,now=claim['lease_until']+2),'IMPORTED')

    def test_18_retry_backoff(self):
        self.add(1);claim=bulk.claim_item(self.db,now=1000)
        self.assertEqual(bulk.fail_item(self.db,claim,now=1001),'QUEUED')
        self.assertIsNone(bulk.claim_item(self.db,now=1002))
        self.assertIsNotNone(bulk.claim_item(self.db,now=1003))

    def test_19_five_failures_to_dlq_equivalent_ingest_failed(self):
        self.add(1);now=1000
        for i in range(5):
            c=bulk.claim_item(self.db,now=now)
            self.assertIsNotNone(c)
            state=bulk.fail_item(self.db,c,now=now)
            self.assertEqual(state,'FAILED' if i==4 else 'QUEUED')
            now+=70
        s=bulk.batch_status(self.db,'ACT-02',self.bid)
        self.assertEqual(s['counts']['failed_ingest'],1)

    def test_20_corrupt_staged_blob_rejected_and_not_published(self):
        x=self.add(1)
        claim=bulk.claim_item(self.db)
        with core.transaction(self.db):
            self.db.execute('UPDATE batch_items SET content=? WHERE id=?',(b'corrupted',x['item_id']))
        self.assertEqual(bulk.settle_item(self.db,claim),'STAGED_DATA_INTEGRITY_MISMATCH')
        self.assertEqual(self.db.execute('SELECT count(*) FROM documents').fetchone()[0],0)

    def test_21_revoked_actor_cannot_import(self):
        self.add(1)
        claim=bulk.claim_item(self.db)
        with core.transaction(self.db):self.db.execute('UPDATE actors SET active=0 WHERE id=?',('ACT-02',))
        # This should be a controlled FAILED rather than lose data or create doc.
        self.assertEqual(bulk.settle_item(self.db,claim),'SOURCE_ACTOR_REVOKED')

    def test_22_worker_dlq_reflected_in_batch_progress(self):
        self.add(1);bulk.seal_batch(self.db,'ACT-02',self.bid)
        self.assertEqual(bulk.process_ingest_once(self.db),'IMPORTED')
        for _ in range(core.MAX_ATTEMPTS):core.process_once(self.db,inject_failure=True)
        s=bulk.batch_status(self.db,'ACT-02',self.bid)
        self.assertEqual(s['counts']['failed_processing'],1)
        self.assertEqual(s['state'],'COMPLETED_WITH_ISSUES')

    def test_23_malware_test_marker_is_not_real_antivirus_pass(self):
        self.add(1,content='EICAR-STANDARD-ANTIVIRUS-TEST-FILE demo')
        bulk.seal_batch(self.db,'ACT-02',self.bid);self.drain()
        s=bulk.batch_status(self.db,'ACT-02',self.bid)
        self.assertEqual(s['counts']['quarantined'],1)
        self.assertEqual(s['state'],'COMPLETED_WITH_ISSUES')

    def test_24_cross_dept_document_acl_preserved_for_bulk(self):
        self.add(1);self.drain()
        doc=self.db.execute('SELECT id FROM documents').fetchone()[0]
        with self.assertRaises(core.AppError):core.get_document(self.db,'ACT-05',doc)
        with self.assertRaises(core.AppError):core.get_document(self.db,'ACT-01',doc)
        self.assertEqual(core.get_document(self.db,'ACT-03',doc)['id'],doc)

    def test_25_files_not_loaded_as_single_batch_json(self):
        self.assertEqual(bulk.MAX_PENDING_ITEMS,2000)
        self.assertGreater(bulk.MAX_BATCH_ITEMS,bulk.MAX_PENDING_ITEMS)
        self.assertLessEqual(core.MAX_UPLOAD,64*1024)

    def test_26_validation_and_bounded_files(self):
        for key in ('../x','s p a c e','', 'a'*129):
            with self.subTest(key=key),self.assertRaises(core.AppError):
                bulk.stage_item(self.db,'ACT-02',self.bid,key,'x.txt','abc')
        with self.assertRaises(core.AppError):self.add(1,content='x'*(core.MAX_UPLOAD+1))

    def test_28_paginated_items_do_not_include_content(self):
        self.add(1,content='not to expose in metadata');self.add(2)
        p=bulk.list_batch_items(self.db,'ACT-02',self.bid,offset=0,limit=1)
        self.assertEqual(len(p['items']),1)
        self.assertNotIn('content',p['items'][0])
        self.assertNotIn('content_sha256',p['items'][0])
        self.assertEqual(len(bulk.list_batch_items(self.db,'ACT-02',self.bid,offset=1,limit=1)['items']),1)

    def test_29_item_listing_requires_same_department_acl(self):
        self.add(1)
        with self.assertRaises(core.AppError):bulk.list_batch_items(self.db,'ACT-05',self.bid)
        with self.assertRaises(core.AppError):bulk.list_batch_items(self.db,'ACT-01',self.bid)

    def test_30_paginated_items_bounded(self):
        for offset,limit in ((-1,10),(0,101),(0,0),(1000001,1)):
            with self.subTest(offset=offset,limit=limit),self.assertRaises(core.AppError):
                bulk.list_batch_items(self.db,'ACT-02',self.bid,offset=offset,limit=limit)

    def test_27_empty_batch_is_represented_without_claiming_azure(self):
        s=bulk.seal_batch(self.db,'ACT-02',self.bid)
        self.assertTrue(s['upload_sealed'])
        self.assertFalse(s['released_for_production'])

if __name__=='__main__':unittest.main()
