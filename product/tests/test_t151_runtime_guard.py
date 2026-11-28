"""T151 deny-only actual-T118-schema guard, stdlib synthetic SQLite harness.

These tests do not claim that the private repository's Web/Worker is in this
portable package; the GitHub runtime wiring is separately exercised in CI.
"""
import hashlib
import os
import sqlite3
import unittest
from dataclasses import replace
from unittest.mock import patch, Mock
from boai import t151_runtime_guard as g


def fixture():
    db=sqlite3.connect(':memory:')
    db.row_factory=sqlite3.Row
    db.execute('CREATE TABLE actors(id TEXT PRIMARY KEY,department INT,role TEXT,synthetic INT,active INT)')
    db.execute('CREATE TABLE documents(id TEXT PRIMARY KEY,department INT,owner TEXT,status TEXT,version INT,content_sha256 TEXT,content BLOB)')
    db.execute('CREATE TABLE document_acl(doc_id TEXT, actor_id TEXT,permission TEXT)')
    for i in range(1,43):
        role=('VIEWER','REGISTRAR','DEPARTMENT_MANAGER')[(i-1)%3]
        db.execute('INSERT INTO actors VALUES(?,?,?,?,?)',(f'ACT-{i:02d}',(i-1)//3+1,role,1,1))
    db.execute('INSERT INTO documents VALUES(?,?,?,?,?,?,?)', ('a'*32,1,'ACT-02','PENDING_DEV_SCAN',1,hashlib.sha256(b'source').hexdigest(),b'source'))
    db.execute('INSERT INTO document_acl VALUES(?,?,?)',('a'*32,'ACT-02','READ'))
    g.initialize(db)
    return db


class RuntimeGuardTests(unittest.TestCase):
    def setUp(self):
        self.db=fixture()
        self.doc='a'*32
        self.actor='ACT-02'
    def tearDown(self):self.db.close()

    def snapshot(self):return g.capture(self.db,self.actor,self.doc)

    def test_001_default_explicit_local_demo(self):
        with patch.dict(os.environ,{g.MODE_ENV:g.DEMO}):
            self.assertEqual(g.mode(),g.DEMO)
            self.assertEqual(g.enforce(self.db,'READ_CONTENT'), 'LOCAL_DEMO_UNPROTECTED_NOT_PRODUCTION')
    def test_002_strict_denies_api_read(self):
        with patch.dict(os.environ,{g.MODE_ENV:g.STRICT}):
            with self.assertRaises(g.SafetyHold):g.enforce(self.db,'READ_CONTENT',actor_id=self.actor,doc_id=self.doc)
    def test_003_unknown_mode_fail_closed(self):
        with patch.dict(os.environ,{g.MODE_ENV:'typo'}):
            with self.assertRaises(g.SafetyHold):g.enforce(self.db,'UPLOAD')
    def test_004_empty_mode_fail_closed(self):
        with patch.dict(os.environ,{g.MODE_ENV:''}):
            self.assertEqual(g.mode(),g.STRICT)
    def test_005_unknown_operation_denied_in_demo(self):
        with patch.dict(os.environ,{g.MODE_ENV:g.DEMO}):
            with self.assertRaises(g.SafetyHold):g.enforce(self.db,'RELEASE_WITH_SPOOFED_APPROVAL')
    def test_006_missing_actor(self):
        with self.assertRaises(g.SafetyHold):g.capture(self.db,'ACT-99',self.doc)
    def test_007_missing_doc(self):
        with self.assertRaises(g.SafetyHold):g.capture(self.db,self.actor,'b'*32)
    def test_008_source_missing(self):
        self.db.execute('UPDATE documents SET content_sha256=?',(None,))
        with self.assertRaises(g.SafetyHold):self.snapshot()
    def test_009_deleted_doc(self):
        self.db.execute("UPDATE documents SET status='DELETED'")
        with self.assertRaises(g.SafetyHold):self.snapshot()
    def test_010_fresh_policy_always_hold(self):
        self.assertEqual(g.review(self.db,self.snapshot()),'HOLD_POLICY_UNAPPROVED')
    def test_011_acl_invalidation_rejects_cached_ticket(self):
        ticket=self.snapshot()
        self.db.execute('DELETE FROM document_acl WHERE actor_id=?',(self.actor,))
        g.invalidate_acl(self.db,self.doc)
        self.assertEqual(g.review(self.db,ticket),'HOLD_RECEIPT_INVALIDATED')
    def test_012_current_acl_readback_detects_untracked_acl_change(self):
        ticket=self.snapshot()
        self.db.execute('INSERT INTO document_acl VALUES(?,?,?)',(self.doc,'ACT-01','READ'))
        self.assertEqual(g.review(self.db,ticket),'HOLD_ACL_CHANGED')
    def test_013_actor_disable_detects_stale_ticket(self):
        ticket=self.snapshot(); self.db.execute('UPDATE actors SET active=0 WHERE id=?',(self.actor,))
        self.assertEqual(g.review(self.db,ticket),'HOLD_SUBJECT_CHANGED')
    def test_014_actor_role_change_detects_stale_ticket(self):
        ticket=self.snapshot(); self.db.execute("UPDATE actors SET role='VIEWER' WHERE id=?",(self.actor,))
        self.assertEqual(g.review(self.db,ticket),'HOLD_SUBJECT_CHANGED')
    def test_015_source_hash_change_detects_stale_ticket(self):
        ticket=self.snapshot();self.db.execute('UPDATE documents SET content_sha256=?',(hashlib.sha256(b'different').hexdigest(),))
        self.assertEqual(g.review(self.db,ticket),'HOLD_SOURCE_CHANGED')
    def test_016_document_retirement_discards_tickets(self):
        ticket=self.snapshot();g.invalidate_document(self.db,self.doc,retired=True)
        self.assertEqual(g.review(self.db,ticket),'HOLD_RECEIPT_INVALIDATED')
        with self.assertRaises(g.SafetyHold):self.snapshot()
    def test_017_policy_rotation_discards_tickets(self):
        ticket=self.snapshot();g.rotate_policy(self.db)
        self.assertEqual(g.review(self.db,ticket),'HOLD_RECEIPT_INVALIDATED')
    def test_018_explicit_actor_revoke_discards_tickets(self):
        ticket=self.snapshot();g.invalidate_actor(self.db,self.actor)
        self.assertEqual(g.review(self.db,ticket),'HOLD_RECEIPT_INVALIDATED')
    def test_019_rollback_restores_epoch_and_receipt(self):
        ticket=self.snapshot();self.db.commit()
        self.db.execute('BEGIN IMMEDIATE');g.invalidate_acl(self.db,self.doc);self.db.rollback()
        self.assertEqual(g.review(self.db,ticket),'HOLD_POLICY_UNAPPROVED')
    def test_020_commit_persists_revocation(self):
        ticket=self.snapshot();self.db.commit();self.db.execute('BEGIN IMMEDIATE')
        g.invalidate_acl(self.db,self.doc);self.db.commit()
        self.assertEqual(g.review(self.db,ticket),'HOLD_RECEIPT_INVALIDATED')
    def test_021_no_executors_even_for_fresh(self):
        f=Mock();r=g.attempt_effect(self.db,self.snapshot(),f)
        f.assert_not_called();self.assertIs(r['authorization_granted'],False);self.assertEqual(r['release'],'NO_GO')
    def test_022_no_executors_after_acl_revocation(self):
        f=Mock();ticket=self.snapshot();g.invalidate_acl(self.db,self.doc);g.attempt_effect(self.db,ticket,f);f.assert_not_called()
    def test_023_fake_receipt_rejected(self):
        self.assertEqual(g.review(self.db,{}),'HOLD_INVALID_RECEIPT')
    def test_024_epoch_bumps_monotonically(self):
        a=g._epochs(self.db,self.doc)[0]
        for i in range(7):g.invalidate_acl(self.db,self.doc)
        self.assertEqual(g._epochs(self.db,self.doc)[0],a+7)
    def test_025_no_secret_or_preview_in_receipts(self):
        r=self.snapshot()
        cols=[x[1] for x in self.db.execute('PRAGMA table_info(t151_guard_receipts)')]
        self.assertNotIn('content',cols);self.assertNotIn('preview5120',cols)
        self.assertNotIn("b'source'",repr(r))
    def test_026_schema_init_idempotent(self):
        g.initialize(self.db);g.initialize(self.db);self.assertEqual(g._policy(self.db),1)
    def test_027_reopened_db_retains_guard(self):
        dump='\n'.join(self.db.iterdump())
        new=sqlite3.connect(':memory:');new.row_factory=sqlite3.Row;new.executescript(dump)
        try:self.assertEqual(g._policy(new),1)
        finally:new.close()
    def test_028_42_actor_roster_all_reject_release(self):
        for i in range(1,43):
            with self.subTest(i=i),patch.dict(os.environ,{g.MODE_ENV:g.STRICT}):
                for action in ('READ_CONTENT','SEARCH','SUMMARIZE','DOWNLOAD','DELETE','MANAGE_ACL','BULK_WORKER_SETTLE','WORKER_SETTLE'):
                    with self.assertRaises(g.SafetyHold):g.enforce(self.db,action,actor_id=f'ACT-{i:02d}',doc_id=self.doc)
    def test_029_invalid_doc_id_type_safe(self):
        with self.assertRaises(g.SafetyHold):g.capture(self.db,self.actor,None)
    def test_031_version_raised_with_unchanged_hash_rejects(self):
        t=self.snapshot();self.db.execute('UPDATE documents SET version=version+1')
        self.assertEqual(g.review(self.db,t),'HOLD_SOURCE_CHANGED')
    def test_032_content_swapped_with_unchanged_hash_rejects(self):
        t=self.snapshot();self.db.execute('UPDATE documents SET content=?',(b'fraud',))
        self.assertEqual(g.review(self.db,t),'HOLD_SOURCE_CHANGED')
    def test_033_untrusted_content_mismatch_denies_capture(self):
        self.db.execute('UPDATE documents SET content=?',(b'fraud',))
        with self.assertRaises(g.SafetyHold):self.snapshot()
    def test_030_new_ticket_after_acl_change_still_held(self):
        g.invalidate_acl(self.db,self.doc)
        self.assertEqual(g.review(self.db,self.snapshot()),'HOLD_POLICY_UNAPPROVED')

if __name__=='__main__':unittest.main()