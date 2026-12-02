"""T144 regression of REAL local T118 Worker/bulk retry and lease fencing.

Synthetic SQLite only. Azure/Defender/production authorization are NOT tested.
"""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from boai import core, bulk, formats


class T144RetryFencing(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'t144.sqlite3'
        self.db=core.connect(self.path)
        core.initialize(self.db)
        self.addCleanup(lambda: self.db.close())
        self.batch=bulk.create_batch(self.db,'ACT-02')['batch_id']

    def doc(self,n):
        return core.upload(self.db,'ACT-02',f'doc{n}.txt',f'worker sample {n}')

    def item(self,n):
        return bulk.stage_item(self.db,'ACT-02',self.batch,f'item{n}',f'item{n}.txt',f'staged sample {n}')

    def count(self,table):
        return self.db.execute('SELECT count(*) FROM '+table).fetchone()[0]

    def test_01_worker_exhausted_head_fairness(self):
        a=self.doc(1);b=self.doc(2)
        old=core.claim_job(self.db,now=1000,lease_seconds=2)
        self.assertEqual(old['doc_id'],a['id'])
        self.db.execute('UPDATE jobs SET attempts=? WHERE id=?',(core.MAX_ATTEMPTS,old['id']))
        next_=core.claim_job(self.db,now=1003,lease_seconds=30)
        self.assertIsNotNone(next_)
        self.assertEqual(next_['doc_id'],b['id'])
        self.assertEqual(self.db.execute('SELECT status FROM jobs WHERE id=?',(old['id'],)).fetchone()[0],'DLQ')
        self.assertEqual(core.settle_job(self.db,next_,now=1004),'EXTRACTIVE_PREVIEW_READY')

    def test_02_worker_expired_failure_token_rejected(self):
        self.doc(2);old=core.claim_job(self.db,now=1000,lease_seconds=2)
        self.assertEqual(core.fail_job(self.db,old,now=1003),'STALE_LEASE_REJECTED')
        self.assertEqual(self.db.execute('SELECT status FROM jobs').fetchone()[0],'LEASED')

    def test_03_worker_old_token_after_takeover(self):
        self.doc(3);old=core.claim_job(self.db,now=1000,lease_seconds=2)
        new=core.claim_job(self.db,now=1003,lease_seconds=30)
        self.assertNotEqual(old['lease_token'],new['lease_token'])
        self.assertEqual(core.fail_job(self.db,old,now=1004),'STALE_LEASE_REJECTED')
        self.assertEqual(core.settle_job(self.db,new,now=1004),'EXTRACTIVE_PREVIEW_READY')

    def test_04_worker_failure_during_valid_lease(self):
        self.doc(4);c=core.claim_job(self.db,now=1000,lease_seconds=20)
        self.assertEqual(core.fail_job(self.db,c,now=1001),'QUEUED')

    def test_05_worker_restart_after_crash(self):
        self.doc(5);old=core.claim_job(self.db,now=1000,lease_seconds=2)
        self.db.close();self.db=core.connect(self.path)
        new=core.claim_job(self.db,now=1003,lease_seconds=30)
        self.assertNotEqual(old['lease_token'],new['lease_token'])
        self.assertEqual(core.settle_job(self.db,old,now=1004),'STALE_LEASE_REJECTED')
        self.assertEqual(core.settle_job(self.db,new,now=1004),'EXTRACTIVE_PREVIEW_READY')

    def test_06_worker_double_settle_no_duplicate_effect(self):
        self.doc(6);c=core.claim_job(self.db,now=1000,lease_seconds=30)
        self.assertEqual(core.settle_job(self.db,c,now=1001),'EXTRACTIVE_PREVIEW_READY')
        self.assertEqual(core.settle_job(self.db,c,now=1002),'STALE_LEASE_REJECTED')
        self.assertEqual(self.db.execute("SELECT count(*) FROM audit WHERE action='WORKER'").fetchone()[0],1)

    def test_07_worker_precommit_exception_rolls_back(self):
        self.doc(7);old=core.claim_job(self.db,now=1000,lease_seconds=2)
        with patch.object(formats,'extract_preview',side_effect=RuntimeError('injected')):
            with self.assertRaises(RuntimeError):core.settle_job(self.db,old,now=1001)
        self.assertEqual(self.db.execute('SELECT status FROM documents').fetchone()[0],'PENDING_DEV_SCAN')
        new=core.claim_job(self.db,now=1003,lease_seconds=30)
        self.assertEqual(core.settle_job(self.db,new,now=1004),'EXTRACTIVE_PREVIEW_READY')

    def test_08_worker_terminal_job_does_not_return_idle_with_next(self):
        for i in range(3):self.doc(10+i)
        old=core.claim_job(self.db,now=1000,lease_seconds=2)
        self.db.execute('UPDATE jobs SET attempts=3 WHERE id=?',(old['id'],))
        new=core.claim_job(self.db,now=1003)
        self.assertIsNotNone(new)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM jobs WHERE status='DLQ'").fetchone()[0],1)

    def test_09_ingest_exhausted_head_fairness(self):
        a=self.item(9);b=self.item(10)
        old=bulk.claim_item(self.db,now=1000,lease_seconds=2)
        self.assertEqual(old['id'],a['item_id'])
        self.db.execute('UPDATE batch_items SET attempts=? WHERE id=?',(bulk.MAX_IMPORT_ATTEMPTS,old['id']))
        new=bulk.claim_item(self.db,now=1003,lease_seconds=30)
        self.assertIsNotNone(new)
        self.assertEqual(new['id'],b['item_id'])
        self.assertEqual(self.db.execute('SELECT state FROM batch_items WHERE id=?',(old['id'],)).fetchone()[0],'FAILED')
        self.assertEqual(bulk.settle_item(self.db,new,now=1004),'IMPORTED')

    def test_10_ingest_expired_failure_token_rejected(self):
        self.item(10);c=bulk.claim_item(self.db,now=1000,lease_seconds=2)
        self.assertEqual(bulk.fail_item(self.db,c,now=1003),'STALE_LEASE_REJECTED')
        self.assertEqual(self.db.execute('SELECT state FROM batch_items').fetchone()[0],'LEASED')

    def test_11_ingest_old_token_after_takeover(self):
        self.item(11);a=bulk.claim_item(self.db,now=1000,lease_seconds=2)
        b=bulk.claim_item(self.db,now=1003,lease_seconds=30)
        self.assertEqual(bulk.fail_item(self.db,a,now=1004),'STALE_LEASE_REJECTED')
        self.assertEqual(bulk.settle_item(self.db,b,now=1004),'IMPORTED')

    def test_12_ingest_double_settle(self):
        self.item(12);c=bulk.claim_item(self.db,now=1000,lease_seconds=30)
        self.assertEqual(bulk.settle_item(self.db,c,now=1001),'IMPORTED')
        self.assertEqual(bulk.settle_item(self.db,c,now=1002),'STALE_LEASE_REJECTED')
        self.assertEqual(self.count('documents'),1)
        self.assertEqual(self.count('jobs'),1)

    def test_13_ingest_precommit_exception_rolls_back(self):
        self.item(13);old=bulk.claim_item(self.db,now=1000,lease_seconds=2)
        with patch.object(core,'audit',side_effect=RuntimeError('injected')):
            with self.assertRaises(RuntimeError):bulk.settle_item(self.db,old,now=1001)
        self.assertEqual(self.count('documents'),0)
        new=bulk.claim_item(self.db,now=1003,lease_seconds=30)
        self.assertEqual(bulk.settle_item(self.db,new,now=1004),'IMPORTED')

    def test_14_ingest_key_replay_after_restart(self):
        x=self.item(14)
        self.db.close();self.db=core.connect(self.path)
        y=self.item(14)
        self.assertTrue(y['idempotent_replay'])
        self.assertEqual(x['item_id'],y['item_id'])
        self.assertEqual(self.count('batch_items'),1)

    def test_15_ingest_key_payload_conflict_rejected(self):
        self.item(15)
        with self.assertRaises(core.AppError) as ex:
            bulk.stage_item(self.db,'ACT-02',self.batch,'item15','item15.txt','modified')
        self.assertEqual(ex.exception.status,409)

    def test_16_ingest_source_bytes_corrupt_fail_closed(self):
        self.item(16);c=bulk.claim_item(self.db,now=1000,lease_seconds=30)
        self.db.execute("UPDATE batch_items SET content=x'1234'")
        self.assertEqual(bulk.settle_item(self.db,c,now=1001),'STAGED_DATA_INTEGRITY_MISMATCH')
        self.assertEqual(self.count('documents'),0)

    def test_17_ingest_actor_revoked_fail_closed(self):
        self.item(17);c=bulk.claim_item(self.db,now=1000,lease_seconds=30)
        self.db.execute("UPDATE actors SET active=0 WHERE id='ACT-02'")
        self.assertEqual(bulk.settle_item(self.db,c,now=1001),'SOURCE_ACTOR_REVOKED')
        self.assertEqual(self.count('documents'),0)

    def test_18_no_azure_or_defender_attestation(self):
        self.doc(18)
        self.assertEqual(core.readiness()['release'],'NO_GO')
        self.assertEqual(core.process_once(self.db),'EXTRACTIVE_PREVIEW_READY')
        self.assertEqual(self.db.execute('SELECT status FROM documents').fetchone()[0],'PREVIEW_READY_DEV_ONLY')


if __name__=='__main__':
    unittest.main()
