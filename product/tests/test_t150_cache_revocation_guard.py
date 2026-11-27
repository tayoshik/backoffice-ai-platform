"""T150 synthetic cache invalidation: all results DENY real access.

No real identity, Azure, Defender, real document data, Redis, SUT wiring,
or external effect executors. The count of matrix *scenarios* differs from
unittest method count. Keep those counts separate in reports.
"""
from dataclasses import replace
import hashlib
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock, patch

from boai import provisional_classification as draft
from boai.cross_surface_guard import SURFACE_ACTIONS
from boai.cache_revocation_guard import (OfflineCacheInvalidator,CacheReceipt,TTL)
from boai.summary_variants import catalog, MARKER
from boai.summary_quality_gate import generate_and_review

SURFACES=(('WEB','VIEW_METADATA'),('API','VIEW_TAGS'),('WORKER','SUMMARIZE'),
          ('SEARCH','SEARCH'),('SUMMARY','SUMMARIZE'),('TAG','EDIT_TAGS'),
          ('DELETE','DELETE'),('DOWNLOAD','DOWNLOAD'))
RAW=MARKER+b'This is synthetic source-only control evidence. Release is denied.\n'
SHA=hashlib.sha256(RAW).hexdigest()
SECOND=hashlib.sha256(b'v2 synthetic not production').hexdigest()


def _doc(dept=1,classification=draft.DRAFT_LEVELS[0]):
    viewer=f'ACT-{(dept-1)*3+1:02d}'
    owner=f'ACT-{(dept-1)*3+2:02d}'
    return draft.Document(f'DOC-syn{dept:02d}00',dept,owner,classification,
                          grants=((viewer,'VIEW_METADATA'),(viewer,'VIEW_TAGS')))


def _safe(tc,r):
    tc.assertEqual(r['release'],'NO_GO')
    tc.assertEqual(r['formal_st'],'0/20')
    tc.assertEqual(r['document_state'],'PENDING_SCAN')
    for k in ('authorization_granted','business_policy_approved','defender_verified_clean',
              'publisher_attested','document_release_authorized','search_index_authorized',
              'summarization_authorized','tags_write_authorized','delete_authorized',
              'download_authorized','broker_settlement_authorized','cache_approval_proven',
              'live_sut_integrated','actor_identity_real','azure_environment_verified'):
        tc.assertIs(r[k],False,k)
    tc.assertNotIn('candidate_text',r)
    tc.assertNotIn('prompt',r)


class OfflineInvalidationTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.path=Path(t.name)/'cache.sqlite3'
        self.sut=OfflineCacheInvalidator(self.path)
        self.doc=_doc()
        _safe(self,self.sut.add_synthetic_doc(self.doc,SHA))

    def cache(self,actor='ACT-01',surface='WEB',operation='VIEW_METADATA',now=1000,**kwargs):
        ticket,r=self.sut.capture(actor,self.doc.doc_id,surface,operation,now=now,**kwargs)
        _safe(self,r)
        return ticket,r

    def test_001_0600_database(self):
        self.assertEqual(self.path.stat().st_mode & 0o777,0o600)
    def test_002_install_not_permission(self):
        self.assertEqual(self.sut.inspect()['synthetic_documents'],1)
    def test_003_capture_never_grants_permission(self):
        t,r=self.cache()
        self.assertEqual(r['state'],'DRAFT_MATCH_DENIED')
        self.assertTrue(r['provisional_policy_match'])
    def test_004_cache_hit_not_permission(self):
        t,r=self.cache()
        result=self.sut.review(t,now=1001)
        _safe(self,result);self.assertEqual(result['state'],'DRAFT_MATCH_DENIED')
    def test_005_underlying_unapproved_policy(self):
        _,r=self.cache(surface='WORKER',operation='SUMMARIZE')
        self.assertIn('HOLD_SCAN',r['state'])
    def test_006_cache_does_not_invoke_executor(self):
        t,_=self.cache();executor=Mock(side_effect=RuntimeError('must not run'))
        _safe(self,self.sut.attempt_effect(t,executor,now=1001));executor.assert_not_called()
    def test_007_even_draft_match_does_not_execute(self):
        t,r=self.cache(actor='ACT-03',surface='DELETE',operation='DELETE')
        self.assertTrue(r['provisional_policy_match'])
        e=Mock();self.sut.attempt_effect(t,e,now=1002);e.assert_not_called()
    def test_008_wrong_department_cannot_capture(self):
        t,r=self.cache(actor='ACT-05')
        self.assertIsNone(t);self.assertEqual(r['state'],'HOLD_SCOPE_OR_REVOKED')
    def test_009_invalid_actor(self):
        t,r=self.cache(actor='ACT-99');self.assertIsNone(t)
    def test_010_unknown_surface(self):
        t,r=self.cache(surface='CLOUD_PUBLISH');self.assertIsNone(t)
    def test_011_surface_operation_mismatch(self):
        t,r=self.cache(surface='WEB',operation='EDIT_TAGS');self.assertIsNone(t)
    def test_012_forged_approval_at_capture(self):
        t,r=self.cache(claimed_approval=True);self.assertIsNone(t)
    def test_013_forged_approval_at_review(self):
        t,_=self.cache();r=self.sut.review(t,now=1001,claimed_approval={'signed':True})
        _safe(self,r);self.assertEqual(r['state'],'HOLD_FORGED_APPROVAL')
    def test_014_forged_approval_at_effect(self):
        t,_=self.cache();e=Mock();r=self.sut.attempt_effect(t,e,now=1001,claimed_approval=True)
        self.assertEqual(r['state'],'HOLD_FORGED_APPROVAL');e.assert_not_called()
    def test_015_ticket_not_valid_before_issue(self):
        t,_=self.cache();self.assertIn('EXPIRED',self.sut.review(t,now=999)['state'])
    def test_016_ticket_expiry(self):
        t,_=self.cache();self.assertIn('EXPIRED',self.sut.review(t,now=1000+TTL)['state'])
    def test_017_boolean_clock_rejected(self):
        t,_=self.cache();self.assertEqual(self.sut.review(t,now=True)['state'],'HOLD_RECEIPT_OR_CLOCK')
    def test_018_broken_nonce(self):
        t,_=self.cache();self.assertEqual(self.sut.review(replace(t,nonce='1'),now=1001)['state'],'HOLD_EXPIRED_OR_FORGED_RECEIPT')
    def test_019_same_shaped_forged_nonce(self):
        t,_=self.cache();self.assertEqual(self.sut.review(replace(t,nonce='0'*32),now=1001)['state'],'HOLD_CACHE_INVALIDATED_OR_FORGED')
    def test_020_actor_id_ticket_forgery(self):
        t,_=self.cache();self.assertEqual(self.sut.review(replace(t,actor_id='ACT-02'),now=1001)['state'],'HOLD_CACHE_INVALIDATED_OR_FORGED')
    def test_021_document_version_ticket_forgery(self):
        t,_=self.cache();self.assertEqual(self.sut.review(replace(t,doc_version=10),now=1001)['state'],'HOLD_CACHE_INVALIDATED_OR_FORGED')
    def test_022_source_pin_ticket_forgery(self):
        t,_=self.cache();self.assertEqual(self.sut.review(replace(t,source_sha256=SECOND),now=1001)['state'],'HOLD_CACHE_INVALIDATED_OR_FORGED')
    def test_023_policy_epoch_ticket_forgery(self):
        t,_=self.cache();self.assertEqual(self.sut.review(replace(t,policy_epoch=3),now=1001)['state'],'HOLD_CACHE_INVALIDATED_OR_FORGED')
    def test_024_surface_ticket_forgery(self):
        t,_=self.cache();self.assertEqual(self.sut.review(replace(t,surface='SEARCH',operation='SEARCH'),now=1001)['state'],'HOLD_CACHE_INVALIDATED_OR_FORGED')
    def test_025_expiry_ticket_forgery(self):
        t,_=self.cache();self.assertEqual(self.sut.review(replace(t,expires_at=t.expires_at+3),now=1001)['state'],'HOLD_EXPIRED_OR_FORGED_RECEIPT')
    def test_026_unsupported_executor(self):
        t,_=self.cache();self.assertEqual(self.sut.attempt_effect(t,None,now=1001)['state'],'HOLD_EXECUTOR_NOT_CALLABLE')
    def test_027_revoke_acl_invalidates(self):
        t,_=self.cache()
        r=self.sut.mutate_acl('ACT-03',self.doc.doc_id,'ACT-01','VIEW_METADATA',grant=False,expected_doc_version=1,expected_acl_epoch=1)
        _safe(self,r);self.assertEqual(r['invalidated_cache_entries'],1)
        self.assertEqual(self.sut.review(t,now=1001)['state'],'HOLD_CACHE_INVALIDATED_OR_FORGED')
    def test_028_revoke_acl_new_ticket_has_no_grant(self):
        self.sut.mutate_acl('ACT-03',self.doc.doc_id,'ACT-01','VIEW_METADATA',grant=False,expected_doc_version=1,expected_acl_epoch=1)
        t,r=self.cache();self.assertFalse(r['provisional_policy_match'])
        self.assertIn('ACL',r['state'])
    def test_029_regrant_after_revoke_still_no_permission(self):
        t,_=self.cache()
        self.sut.mutate_acl('ACT-03',self.doc.doc_id,'ACT-01','VIEW_METADATA',grant=False,expected_doc_version=1,expected_acl_epoch=1)
        r=self.sut.mutate_acl('ACT-03',self.doc.doc_id,'ACT-01','VIEW_METADATA',grant=True,expected_doc_version=2,expected_acl_epoch=2)
        _safe(self,r)
        self.assertEqual(self.sut.review(t,now=1002)['state'],'HOLD_CACHE_INVALIDATED_OR_FORGED')
        _,fresh=self.cache();self.assertEqual(fresh['state'],'DRAFT_MATCH_DENIED')
    def test_030_unchanged_acl_is_hold(self):
        r=self.sut.mutate_acl('ACT-03',self.doc.doc_id,'ACT-01','VIEW_METADATA',grant=True,expected_doc_version=1,expected_acl_epoch=1)
        self.assertEqual(r['state'],'HOLD_NO_ACL_CHANGE')
    def test_031_stale_acl_cas(self):
        self.sut.mutate_acl('ACT-03',self.doc.doc_id,'ACT-01','VIEW_METADATA',grant=False,expected_doc_version=1,expected_acl_epoch=1)
        r=self.sut.mutate_acl('ACT-03',self.doc.doc_id,'ACT-01','VIEW_TAGS',grant=False,expected_doc_version=1,expected_acl_epoch=1)
        self.assertEqual(r['state'],'HOLD_STALE_CAS')
    def test_032_registrar_cannot_revoke(self):
        r=self.sut.mutate_acl('ACT-02',self.doc.doc_id,'ACT-01','VIEW_METADATA',grant=False,expected_doc_version=1,expected_acl_epoch=1)
        self.assertEqual(r['state'],'HOLD_MANAGER_OR_DEPARTMENT')
    def test_033_cross_department_manager_cannot_revoke(self):
        r=self.sut.mutate_acl('ACT-06',self.doc.doc_id,'ACT-01','VIEW_METADATA',grant=False,expected_doc_version=1,expected_acl_epoch=1)
        self.assertEqual(r['state'],'HOLD_MANAGER_OR_DEPARTMENT')
    def test_034_foreign_grantee_cannot_revoke(self):
        r=self.sut.mutate_acl('ACT-03',self.doc.doc_id,'ACT-04','VIEW_METADATA',grant=False,expected_doc_version=1,expected_acl_epoch=1)
        self.assertEqual(r['state'],'HOLD_MANAGER_OR_DEPARTMENT')
    def test_035_tag_edit_grant_rejected(self):
        r=self.sut.mutate_acl('ACT-03',self.doc.doc_id,'ACT-01','EDIT_TAGS',grant=True,expected_doc_version=1,expected_acl_epoch=1)
        self.assertEqual(r['state'],'HOLD_MUTATION_INPUT')
    def test_036_unknown_grantee(self):
        r=self.sut.mutate_acl('ACT-03',self.doc.doc_id,'ACT-99','VIEW_TAGS',grant=True,expected_doc_version=1,expected_acl_epoch=1)
        self.assertEqual(r['state'],'HOLD_MUTATION_INPUT')
    def test_037_mutate_bool_cas_rejected(self):
        r=self.sut.mutate_acl('ACT-03',self.doc.doc_id,'ACT-01','VIEW_TAGS',grant=False,expected_doc_version=True,expected_acl_epoch=1)
        self.assertEqual(r['state'],'HOLD_MUTATION_INPUT')
    def test_038_classification_change_invalidates(self):
        t,_=self.cache()
        r=self.sut.change_classification('ACT-03',self.doc.doc_id,'T141_DRAFT_RESTRICTED',expected_doc_version=1)
        self.assertEqual(r['invalidated_cache_entries'],1)
        self.assertEqual(self.sut.review(t,now=1001)['state'],'HOLD_CACHE_INVALIDATED_OR_FORGED')
        _,new=self.cache();self.assertIn('RESTRICTED',new['state'])
    def test_039_classification_noop(self):
        r=self.sut.change_classification('ACT-03',self.doc.doc_id,draft.DRAFT_LEVELS[0],expected_doc_version=1)
        self.assertEqual(r['state'],'HOLD_NO_CLASSIFICATION_CHANGE')
    def test_040_classification_stale_cas(self):
        self.sut.change_classification('ACT-03',self.doc.doc_id,'T141_DRAFT_CONFIDENTIAL',expected_doc_version=1)
        self.assertEqual(self.sut.change_classification('ACT-03',self.doc.doc_id,'T141_DRAFT_RESTRICTED',expected_doc_version=1)['state'],'HOLD_STALE_CAS')
    def test_041_classification_unknown(self):
        self.assertEqual(self.sut.change_classification('ACT-03',self.doc.doc_id,'APPROVED',expected_doc_version=1)['state'],'HOLD_CLASSIFICATION_INPUT')
    def test_042_classification_manager_required(self):
        self.assertEqual(self.sut.change_classification('ACT-01',self.doc.doc_id,'T141_DRAFT_CONFIDENTIAL',expected_doc_version=1)['state'],'HOLD_MANAGER_OR_DOCUMENT')
    def test_043_source_version_change_invalidates(self):
        t,_=self.cache();r=self.sut.change_source('ACT-03',self.doc.doc_id,SECOND,expected_doc_version=1)
        _safe(self,r);self.assertEqual(r['invalidated_cache_entries'],1)
        self.assertEqual(self.sut.review(t,now=1001)['state'],'HOLD_CACHE_INVALIDATED_OR_FORGED')
    def test_044_source_same_noop(self):
        self.assertEqual(self.sut.change_source('ACT-03',self.doc.doc_id,SHA,expected_doc_version=1)['state'],'HOLD_NO_SOURCE_CHANGE')
    def test_045_source_bad_sha(self):
        self.assertEqual(self.sut.change_source('ACT-03',self.doc.doc_id,'x',expected_doc_version=1)['state'],'HOLD_SOURCE_INPUT')
    def test_046_source_manager_required(self):
        self.assertEqual(self.sut.change_source('ACT-01',self.doc.doc_id,SECOND,expected_doc_version=1)['state'],'HOLD_MANAGER_OR_DOCUMENT')
    def test_047_disable_actor_invalidates(self):
        t,_=self.cache();r=self.sut.disable_actor('ACT-03','ACT-01')
        _safe(self,r);self.assertEqual(r['invalidated_cache_entries'],1)
        self.assertEqual(self.sut.review(t,now=1001)['state'],'HOLD_CACHE_INVALIDATED_OR_FORGED')
        t,new=self.cache();self.assertIsNone(t)
    def test_048_disable_actor_crossdept_manager_rejected(self):
        self.assertEqual(self.sut.disable_actor('ACT-06','ACT-01')['state'],'HOLD_MANAGER_OR_DEPARTMENT')
    def test_049_disable_actor_viewer_rejected(self):
        self.assertEqual(self.sut.disable_actor('ACT-01','ACT-02')['state'],'HOLD_MANAGER_OR_DEPARTMENT')
    def test_050_double_disable_is_hold(self):
        self.sut.disable_actor('ACT-03','ACT-01')
        self.assertEqual(self.sut.disable_actor('ACT-03','ACT-01')['state'],'HOLD_ACTOR_UNAVAILABLE')
    def test_051_policy_rotate_invalidates_all(self):
        old=[self.cache(surface=s,operation=o)[0] for s,o in SURFACES]
        r=self.sut.rotate_policy(expected_policy_epoch=1)
        _safe(self,r);self.assertEqual(r['invalidated_cache_entries'],8)
        self.assertTrue(all(self.sut.review(t,now=1001)['state']=='HOLD_CACHE_INVALIDATED_OR_FORGED' for t in old))
        self.assertEqual(self.sut.inspect()['policy_epoch'],2)
    def test_052_policy_stale_cas(self):
        self.sut.rotate_policy(expected_policy_epoch=1)
        self.assertEqual(self.sut.rotate_policy(expected_policy_epoch=1)['state'],'HOLD_STALE_CAS')
    def test_053_policy_forged_approval(self):
        self.assertEqual(self.sut.rotate_policy(expected_policy_epoch=1,claimed_approval=True)['state'],'HOLD_POLICY_INPUT_OR_APPROVAL')
    def test_054_policy_bool_cas_invalid(self):
        self.assertEqual(self.sut.rotate_policy(expected_policy_epoch=True)['state'],'HOLD_POLICY_INPUT_OR_APPROVAL')
    def test_055_policy_new_cache_denied(self):
        self.sut.rotate_policy(expected_policy_epoch=1)
        _,r=self.cache();self.assertEqual(r['state'],'DRAFT_MATCH_DENIED')
    def test_056_retire_invalidates(self):
        t,_=self.cache();r=self.sut.retire_document('ACT-03',self.doc.doc_id,expected_doc_version=1)
        self.assertEqual(r['invalidated_cache_entries'],1)
        self.assertEqual(self.sut.review(t,now=1001)['state'],'HOLD_CACHE_INVALIDATED_OR_FORGED')
        tk,_=self.cache();self.assertIsNone(tk)
    def test_057_retire_stale_cas(self):
        self.sut.retire_document('ACT-03',self.doc.doc_id,expected_doc_version=1)
        self.assertEqual(self.sut.retire_document('ACT-03',self.doc.doc_id,expected_doc_version=1)['state'],'HOLD_MANAGER_OR_DOCUMENT')
    def test_058_retire_manager_required(self):
        self.assertEqual(self.sut.retire_document('ACT-01',self.doc.doc_id,expected_doc_version=1)['state'],'HOLD_MANAGER_OR_DOCUMENT')
    def test_059_duplicate_fixture_rejected(self):
        with self.assertRaises(ValueError):self.sut.add_synthetic_doc(self.doc,SHA)
    def test_060_unsafe_fixture_rejected(self):
        with self.assertRaises(ValueError):self.sut.add_synthetic_doc(replace(self.doc,doc_id='../secret'),SHA)
    def test_061_unknown_file_hash_rejected(self):
        with self.assertRaises(ValueError):self.sut.add_synthetic_doc(replace(self.doc,doc_id='DOC-extra02'),'<not_sha>')
    def test_062_new_document_after_restart(self):
        first=self.sut.inspect();self.sut=OfflineCacheInvalidator(self.path)
        self.assertEqual(self.sut.inspect()['synthetic_documents'],first['synthetic_documents'])
    def test_063_old_receipt_persists_as_denied_after_restart(self):
        t,_=self.cache();self.sut=OfflineCacheInvalidator(self.path)
        self.assertEqual(self.sut.review(t,now=1001)['state'],'DRAFT_MATCH_DENIED')
    def test_064_revoked_cache_cannot_reappear_after_restart(self):
        t,_=self.cache();self.sut.mutate_acl('ACT-03',self.doc.doc_id,'ACT-01','VIEW_METADATA',grant=False,expected_doc_version=1,expected_acl_epoch=1)
        self.sut=OfflineCacheInvalidator(self.path)
        self.assertEqual(self.sut.review(t,now=1001)['state'],'HOLD_CACHE_INVALIDATED_OR_FORGED')
    def test_065_concurrent_client_sees_revocation(self):
        t,_=self.cache();other=OfflineCacheInvalidator(self.path)
        other.mutate_acl('ACT-03',self.doc.doc_id,'ACT-01','VIEW_METADATA',grant=False,expected_doc_version=1,expected_acl_epoch=1)
        self.assertEqual(self.sut.review(t,now=1001)['state'],'HOLD_CACHE_INVALIDATED_OR_FORGED')
    def test_066_multi_client_policy_cas(self):
        other=OfflineCacheInvalidator(self.path)
        other.rotate_policy(expected_policy_epoch=1)
        self.assertEqual(self.sut.rotate_policy(expected_policy_epoch=1)['state'],'HOLD_STALE_CAS')
    def test_067_rollback_before_commit_restores_cache(self):
        t,_=self.cache()
        with patch.object(OfflineCacheInvalidator,'_log',side_effect=RuntimeError('injected before commit')):
            with self.assertRaises(RuntimeError):
                self.sut.mutate_acl('ACT-03',self.doc.doc_id,'ACT-01','VIEW_METADATA',grant=False,expected_doc_version=1,expected_acl_epoch=1)
        self.assertEqual(self.sut.review(t,now=1001)['state'],'DRAFT_MATCH_DENIED')
    def test_068_after_commit_replay_is_cas_rejected(self):
        t,_=self.cache();self.sut.mutate_acl('ACT-03',self.doc.doc_id,'ACT-01','VIEW_METADATA',grant=False,expected_doc_version=1,expected_acl_epoch=1)
        self.sut=OfflineCacheInvalidator(self.path)
        self.assertEqual(self.sut.mutate_acl('ACT-03',self.doc.doc_id,'ACT-01','VIEW_METADATA',grant=False,expected_doc_version=1,expected_acl_epoch=1)['state'],'HOLD_STALE_CAS')
        self.assertEqual(self.sut.review(t,now=1001)['state'],'HOLD_CACHE_INVALIDATED_OR_FORGED')
    def test_069_invalidation_sequence_monotonic(self):
        a=self.sut.rotate_policy(expected_policy_epoch=1)
        b=self.sut.rotate_policy(expected_policy_epoch=2)
        self.assertEqual(b['invalidation_sequence'],a['invalidation_sequence']+1)
    def test_070_real_document_never_stored(self):
        with sqlite3.connect(self.path) as db:
            tables=[r[0] for r in db.execute('SELECT name FROM sqlite_master WHERE type=?',('table',))]
            self.assertNotIn('document_content',tables)
            self.assertNotIn('summary_text',tables)
    def test_071_no_cache_positive_schema(self):
        with sqlite3.connect(self.path) as db:
            c=[r[1] for r in db.execute('PRAGMA table_info(receipts)')]
            self.assertNotIn('authorized',c)
            self.assertNotIn('bearer',c)
    def test_072_effect_held_after_classification_change(self):
        t,_=self.cache();self.sut.change_classification('ACT-03',self.doc.doc_id,'T141_DRAFT_CONFIDENTIAL',expected_doc_version=1)
        e=Mock();result=self.sut.attempt_effect(t,e,now=1001)
        e.assert_not_called();self.assertIn('INVALIDATED',result['state'])
    def test_073_effect_held_after_policy_change(self):
        t,_=self.cache();self.sut.rotate_policy(expected_policy_epoch=1)
        e=Mock();result=self.sut.attempt_effect(t,e,now=1001)
        e.assert_not_called();self.assertIn('INVALIDATED',result['state'])
    def test_074_effect_held_after_source_change(self):
        t,_=self.cache();self.sut.change_source('ACT-03',self.doc.doc_id,SECOND,expected_doc_version=1)
        e=Mock();result=self.sut.attempt_effect(t,e,now=1001)
        e.assert_not_called();self.assertIn('INVALIDATED',result['state'])
    def test_075_grant_tags_then_revoke_across_8_surfaces(self):
        tickets=[self.cache(surface=s,operation=o)[0] for s,o in SURFACES]
        self.sut.mutate_acl('ACT-03',self.doc.doc_id,'ACT-01','VIEW_TAGS',grant=False,expected_doc_version=1,expected_acl_epoch=1)
        self.assertTrue(all(self.sut.review(t,now=1001)['state']=='HOLD_CACHE_INVALIDATED_OR_FORGED' for t in tickets))
    def test_076_source_pin_not_changed_by_policy_rotate(self):
        self.sut.rotate_policy(expected_policy_epoch=1)
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute('SELECT source_sha FROM docs').fetchone()[0],SHA)
    def test_077_policy_cannot_be_approved_by_caller(self):
        self.sut.rotate_policy(expected_policy_epoch=1)
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute('SELECT business_approved FROM policy').fetchone()[0],0)
    def test_078_strict_policy_database_check(self):
        with sqlite3.connect(self.path) as db:
            db.execute('UPDATE policy SET business_approved=1')
        with self.assertRaises(ValueError):OfflineCacheInvalidator(self.path)
    def test_079_rogue_roster_id_rejected(self):
        with sqlite3.connect(self.path) as db:
            db.execute("INSERT INTO actors VALUES('ACT-99',1,1,1)")
        with self.assertRaises(ValueError):OfflineCacheInvalidator(self.path)
    def test_080_symlink_db_is_rejected(self):
        link=self.path.parent/'link.sqlite3';link.symlink_to(self.path)
        with self.assertRaises(ValueError):OfflineCacheInvalidator(link)
    def test_081_world_readable_db_rejected(self):
        self.path.chmod(0o644)
        with self.assertRaises(ValueError):OfflineCacheInvalidator(self.path)
    def test_082_matrix_42_actors_3_classes_8_surfaces(self):
        """1008 distinct assertions under one unittest subTest method."""
        for dept in range(2,15):self.sut.add_synthetic_doc(_doc(dept),SHA)
        # The initial dept=1 object is INTERNAL. Other classifications use
        # unique doc IDs: no source data, only SHA and provisional metadata.
        for klass in draft.DRAFT_LEVELS:
            for dept in range(1,15):
                doc=_doc(dept,klass)
                docid=f'DOC-c{draft.DRAFT_LEVELS.index(klass)}d{dept:02d}xxxx'
                self.sut.add_synthetic_doc(replace(doc,doc_id=docid),SHA)
        count=0
        for actor_idx in range(1,43):
            actor=f'ACT-{actor_idx:02d}'
            dept=draft.actor_slot(actor)[0]
            for level_idx,level in enumerate(draft.DRAFT_LEVELS):
                docid=f'DOC-c{level_idx}d{dept:02d}xxxx'
                for surface,action in SURFACES:
                    with self.subTest(actor=actor,classification=level,surface=surface):
                        ticket,verdict=self.sut.capture(actor,docid,surface,action,now=1000)
                        self.assertIsNotNone(ticket)
                        _safe(self,verdict)
                        _safe(self,self.sut.review(ticket,now=1001))
                        count+=1
        self.assertEqual(count,42*3*8)
    def test_083_all_8_surfaces_invalidated_atomically(self):
        tickets=[self.cache(surface=s,operation=o)[0] for s,o in SURFACES]
        r=self.sut.change_classification('ACT-03',self.doc.doc_id,'T141_DRAFT_RESTRICTED',expected_doc_version=1)
        self.assertEqual(r['invalidated_cache_entries'],8)
        for ticket in tickets:self.assertEqual(self.sut.review(ticket,now=1001)['state'],'HOLD_CACHE_INVALIDATED_OR_FORGED')
    def test_084_first_class_new_privilege_does_not_change_release(self):
        self.sut.mutate_acl('ACT-03',self.doc.doc_id,'ACT-01','VIEW_METADATA',grant=False,expected_doc_version=1,expected_acl_epoch=1)
        self.sut.mutate_acl('ACT-03',self.doc.doc_id,'ACT-01','VIEW_METADATA',grant=True,expected_doc_version=2,expected_acl_epoch=2)
        _,result=self.cache();_safe(self,result)
    def test_085_document_owner_classification_never_bypasses(self):
        ticket,r=self.cache(actor='ACT-02',surface='API',operation='READ_CONTENT')
        self.assertEqual(r['state'],'HOLD_DRAFT_HOLD_SCAN_NOT_AUTHENTICATED')
    def test_086_unknown_new_action_rejected(self):
        _,r=self.cache(surface='API',operation='RELEASE_DOCUMENT')
        self.assertEqual(r['state'],'HOLD_SURFACE_OPERATION_MISMATCH')
    def test_087_delete_action_provisional_only(self):
        _,r=self.cache(actor='ACT-03',surface='DELETE',operation='DELETE')
        self.assertTrue(r['provisional_policy_match']);_safe(self,r)
    def test_088_explicit_privacy_scan_no_content(self):
        with sqlite3.connect(self.path) as db:
            b=str(db.execute('SELECT sql FROM sqlite_master WHERE name=?',('receipts',)).fetchone()[0])
            for forbidden in ('candidate_text','source_bytes','prompt_text'):
                self.assertNotIn(forbidden,b)
    def test_089_dead_cache_removed_on_actor_disable(self):
        tickets=[self.cache(surface=s,operation=o)[0] for s,o in SURFACES]
        r=self.sut.disable_actor('ACT-03','ACT-01')
        self.assertEqual(r['invalidated_cache_entries'],8)
        for ticket in tickets:self.assertIn('INVALIDATED',self.sut.review(ticket,now=1001)['state'])
    def test_090_other_departments_cache_untouched_but_denied(self):
        self.sut.add_synthetic_doc(_doc(2),SHA)
        t,_=self.cache()
        t2,r2=self.sut.capture('ACT-04','DOC-syn0200','WEB','VIEW_METADATA',now=1000)
        self.assertIsNotNone(t2);_safe(self,r2)
        self.sut.mutate_acl('ACT-03',self.doc.doc_id,'ACT-01','VIEW_METADATA',grant=False,expected_doc_version=1,expected_acl_epoch=1)
        self.assertIn('INVALIDATED',self.sut.review(t,now=1001)['state'])
        self.assertEqual(self.sut.review(t2,now=1001)['state'],'DRAFT_MATCH_DENIED')
    def test_091_even_uncached_action_never_executes(self):
        e=Mock();r=self.sut.attempt_effect(None,e,now=1000)
        e.assert_not_called();_safe(self,r)
    def test_092_unknown_receipt_type(self):
        self.assertEqual(self.sut.review({'nonce':'abc'},now=1000)['state'],'HOLD_RECEIPT_OR_CLOCK')
    def test_093_document_version_stamp_is_nonzero(self):
        t,_=self.cache();self.assertEqual(t.doc_version,1)
    def test_094_audit_row_has_no_sensitive_payload(self):
        self.sut.rotate_policy(expected_policy_epoch=1)
        with sqlite3.connect(self.path) as db:
            c=[r[1] for r in db.execute('PRAGMA table_info(invalidations)')]
            self.assertNotIn('content',c);self.assertNotIn('secret',c)
    def test_095_all_cache_entries_cleared_policy_rotation(self):
        for s,o in SURFACES:self.cache(surface=s,operation=o)
        self.assertEqual(self.sut.inspect()['cached_receipt_count'],8)
        self.sut.rotate_policy(expected_policy_epoch=1)
        self.assertEqual(self.sut.inspect()['cached_receipt_count'],0)
    def test_096_all_cache_entries_cleared_acl_revoke(self):
        for s,o in SURFACES:self.cache(surface=s,operation=o)
        self.sut.mutate_acl('ACT-03',self.doc.doc_id,'ACT-01','VIEW_TAGS',grant=False,expected_doc_version=1,expected_acl_epoch=1)
        self.assertEqual(self.sut.inspect()['cached_receipt_count'],0)
    def test_097_invalid_sqlite_path_rejected(self):
        with self.assertRaises(ValueError):OfflineCacheInvalidator('relative.sqlite')
    def test_098_unknown_owner_document_rejected(self):
        with self.assertRaises(ValueError):self.sut.add_synthetic_doc(replace(self.doc,owner='ACT-05',doc_id='DOC-extra03'),SHA)
    def test_099_unknown_department_document_rejected(self):
        with self.assertRaises(ValueError):self.sut.add_synthetic_doc(replace(self.doc,department=15,doc_id='DOC-extra04'),SHA)
    def test_100_unknown_grant_document_rejected(self):
        with self.assertRaises(ValueError):self.sut.add_synthetic_doc(replace(self.doc,grants=(('ACT-05','VIEW_TAGS'),),doc_id='DOC-extra05'),SHA)


class T150VariantEvidenceChecks(unittest.TestCase):
    """84 synthetic T147/T148 variant checks; no LLM, no scheduler execution."""
    def check_variant(self,v):
        result=generate_and_review(v,RAW,pinned_sha256=SHA)
        self.assertEqual(result['state'],'SYNTHETIC_REFERENCE_FIDELITY_HOLD')
        self.assertFalse(result['summarization_authorized'])
        self.assertFalse(result['document_release_authorized'])
        self.assertEqual(result['formal_st'],'0/20')


def _create_variant_test(variant):
    def run(self):
        self.check_variant(variant)
    run.__name__='test_variant_'+variant.key.replace('-','_')
    return run

for _variant in catalog():
    setattr(T150VariantEvidenceChecks,'test_variant_'+_variant.key.replace('-','_'),_create_variant_test(_variant))

if __name__=='__main__':unittest.main()
