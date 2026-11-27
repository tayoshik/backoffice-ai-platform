"""GitHub-only T151 verification against the unchanged private T118 runtime.

Run with product root in PYTHONPATH. The portable offline package does not
include core.py or the actual Web server and does not count these as passed.
"""
import hashlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from boai import core, bulk, t151_runtime_guard as guard


class ActualT118SecurityModeTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.db=core.connect(Path(self.tmp.name)/'t118.sqlite3')
        core.initialize(self.db)
    def tearDown(self):
        self.db.close();self.tmp.cleanup()

    def upload_dev(self, content='Synthetic source text for metadata tests'):
        with patch.dict(os.environ,{guard.MODE_ENV:guard.DEMO}):
            return core.upload(self.db,'ACT-02','t151.txt',content)

    def strict(self):
        return patch.dict(os.environ,{guard.MODE_ENV:guard.STRICT})

    def held(self,call):
        with self.strict(),self.assertRaises(core.AppError) as ctx:
            call()
        self.assertEqual((ctx.exception.status,ctx.exception.code),
                         (423,guard.SafetyHold.code))

    def test_01_runtime_ready_never_production(self):
        r=core.readiness()
        self.assertEqual((r['formal_st'],r['release']),('0/20','NO_GO'))
        self.assertFalse(r['t151_business_authorized'])

    def test_02_guard_ddl_installed_on_actual_database(self):
        names={x[0] for x in self.db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertIn('t151_guard_epochs',names)
        self.assertIn('t151_guard_receipts',names)
        self.assertIn('t151_guard_config',names)

    def test_03_default_legacy_local_demo_still_operates(self):
        d=self.upload_dev()
        with patch.dict(os.environ,{guard.MODE_ENV:guard.DEMO}):
            self.assertEqual(core.get_document(self.db,'ACT-02',d['id'])['id'],d['id'])
            self.assertEqual(len(core.list_documents(self.db,'ACT-02')),1)

    def test_04_strict_denies_direct_upload(self):
        self.held(lambda:core.upload(self.db,'ACT-02','blocked.txt','test'))
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM documents').fetchone()[0],0)

    def test_05_strict_denies_direct_read(self):
        d=self.upload_dev()
        self.held(lambda:core.get_document(self.db,'ACT-02',d['id']))

    def test_06_strict_denies_direct_search(self):
        self.upload_dev()
        self.held(lambda:core.list_documents(self.db,'ACT-02','synthetic'))

    def test_07_strict_denies_acl_mutation(self):
        d=self.upload_dev()
        self.held(lambda:core.set_document_acl(self.db,'ACT-03',d['id'],'ACT-01',True))
        self.assertIsNone(self.db.execute('SELECT 1 FROM document_acl WHERE doc_id=? AND actor_id=?',(d['id'],'ACT-01')).fetchone())

    def test_08_strict_denies_document_deletion(self):
        d=self.upload_dev()
        self.held(lambda:core.delete_document(self.db,'ACT-03',d['id']))
        self.assertNotEqual(self.db.execute('SELECT status FROM documents WHERE id=?',(d['id'],)).fetchone()[0],'DELETED')

    def test_09_strict_denies_worker_claim(self):
        self.upload_dev();self.held(lambda:core.claim_job(self.db))
        self.assertEqual(self.db.execute('SELECT status FROM jobs').fetchone()[0],'QUEUED')

    def test_10_strict_denies_worker_processing(self):
        self.upload_dev();self.held(lambda:core.process_once(self.db))

    def test_11_strict_denies_bulk_create_and_status(self):
        with patch.dict(os.environ,{guard.MODE_ENV:guard.DEMO}):
            b=bulk.create_batch(self.db,'ACT-02')['batch_id']
        self.held(lambda:bulk.create_batch(self.db,'ACT-02'))
        self.held(lambda:bulk.batch_status(self.db,'ACT-02',b))

    def test_12_strict_denies_bulk_worker_lease(self):
        self.held(lambda:bulk.claim_item(self.db))

    def test_13_acl_mutation_atomic_invalidation(self):
        d=self.upload_dev()
        t=guard.capture(self.db,'ACT-02',d['id'])
        with patch.dict(os.environ,{guard.MODE_ENV:guard.DEMO}):
            core.set_document_acl(self.db,'ACT-03',d['id'],'ACT-01',True)
        self.assertEqual(guard.review(self.db,t),'HOLD_RECEIPT_INVALIDATED')

    def test_14_acl_revocation_atomic_invalidation(self):
        d=self.upload_dev()
        with patch.dict(os.environ,{guard.MODE_ENV:guard.DEMO}):
            core.set_document_acl(self.db,'ACT-03',d['id'],'ACT-01',True)
        t=guard.capture(self.db,'ACT-02',d['id'])
        with patch.dict(os.environ,{guard.MODE_ENV:guard.DEMO}):
            core.set_document_acl(self.db,'ACT-03',d['id'],'ACT-01',False)
        self.assertEqual(guard.review(self.db,t),'HOLD_RECEIPT_INVALIDATED')

    def test_15_delete_atomic_invalidation(self):
        d=self.upload_dev()
        t=guard.capture(self.db,'ACT-02',d['id'])
        with patch.dict(os.environ,{guard.MODE_ENV:guard.DEMO}):
            core.delete_document(self.db,'ACT-03',d['id'])
        self.assertIn(guard.review(self.db,t),('HOLD_SOURCE_REMOVED','HOLD_RECEIPT_INVALIDATED'))
        self.assertEqual(guard._epochs(self.db,d['id'])[2],1)

    def test_16_failed_acl_audit_rolls_back_epoch(self):
        d=self.upload_dev()
        t=guard.capture(self.db,'ACT-02',d['id'])
        with patch.dict(os.environ,{guard.MODE_ENV:guard.DEMO}),patch.object(core,'audit',side_effect=RuntimeError('synthetic fault')):
            with self.assertRaises(RuntimeError):
                core.set_document_acl(self.db,'ACT-03',d['id'],'ACT-01',True)
        self.assertEqual(guard.review(self.db,t),'HOLD_POLICY_UNAPPROVED')

    def test_17_strict_mode_denies_core_audit(self):
        self.held(lambda:core.audit_events(self.db,'ACT-03'))

    def test_18_strict_guard_errors_do_not_change_documents(self):
        d=self.upload_dev()
        row=self.db.execute('SELECT version,content_sha256 FROM documents WHERE id=?',(d['id'],)).fetchone()
        self.held(lambda:core.get_document(self.db,'ACT-02',d['id']))
        after=self.db.execute('SELECT version,content_sha256 FROM documents WHERE id=?',(d['id'],)).fetchone()
        self.assertEqual(tuple(row),tuple(after))

if __name__ == '__main__':unittest.main()