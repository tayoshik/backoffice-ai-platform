"""T142 offline-only role/department/ACL epoch propagation and safe dry-runs.

Each synthetic scenario is an independent unittest and grants no real access.
"""
from dataclasses import replace
from pathlib import Path
import os
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock

from boai.provisional_classification import Document, DRAFT_LEVELS, ROLES, READ_PERMISSIONS, actor_slot
from boai.cross_surface_guard import (OfflineCrossSurfaceGuard, OfflineTicket,
    SURFACE_ACTIONS, inspect_t118_classification_gap)

TIME = 1000
DOC = 'DOC-doc001'
OPS = {'WEB':'VIEW_METADATA','API':'VIEW_METADATA','WORKER':'SUMMARIZE',
       'SEARCH':'SEARCH','SUMMARY':'SUMMARIZE','TAG':'VIEW_TAGS',
       'DELETE':'DELETE','DOWNLOAD':'DOWNLOAD'}


def make_doc(dept=1,classification='T141_DRAFT_INTERNAL',document_id=DOC):
    first=(dept-1)*3+1
    return Document(doc_id=document_id,department=dept,owner=f'ACT-{first+1:02d}',
                    classification=classification,grants=((f'ACT-{first:02d}','VIEW_METADATA'),
                                                      (f'ACT-{first:02d}','VIEW_TAGS')))


def check_denied(test, result):
    for key in ('authorization_granted','business_policy_approved','classification_canonical',
                'document_release_authorized','search_index_authorized',
                'summarization_authorized','tags_write_authorized','delete_authorized',
                'broker_settlement_authorized','download_authorized',
                'publisher_attested','defender_verified_clean','t118_enforcement_integrated'):
        test.assertIs(result[key],False,key)
    test.assertEqual(result['document_state'],'PENDING_SCAN')
    test.assertEqual(result['release'],'NO_GO')
    test.assertEqual(result['evidence_scope'],'OFFLINE_SYNTHETIC_ACL_SIMULATOR')
    test.assertFalse(result['state'].startswith('ALLOW'))


class CrossSurfaceTests(unittest.TestCase):
    def setUp(self):
        self.g=OfflineCrossSurfaceGuard()
        self.addCleanup(lambda: self.g.close())
        self.g.install_test_document(make_doc())
        self.ticket=self.g.issue_offline_ticket('ACT-01',DOC,now=TIME)

    def check(self,state='DRAFT_MATCH_DENIED',*,ticket=None,surface='WEB',action='VIEW_METADATA',now=TIME,**extra):
        r=self.g.review(self.ticket if ticket is None else ticket,surface,action,now=now,**extra)
        self.assertEqual(r['state'],state,r)
        check_denied(self,r)
        return r

    def test_001_provisional_metadata_remains_denied(self):self.check()
    def test_002_tag_metadata_remains_denied(self):self.check(surface='TAG',action='VIEW_TAGS')
    def test_003_true_content_read_held(self):self.check('HOLD_DRAFT_HOLD_SCAN_NOT_AUTHENTICATED',surface='WEB',action='READ_CONTENT')
    def test_004_search_held(self):self.check('HOLD_DRAFT_HOLD_SCAN_NOT_AUTHENTICATED',surface='SEARCH',action='SEARCH')
    def test_005_summary_held(self):self.check('HOLD_DRAFT_HOLD_SCAN_NOT_AUTHENTICATED',surface='SUMMARY',action='SUMMARIZE')
    def test_006_worker_held(self):self.check('HOLD_DRAFT_HOLD_SCAN_NOT_AUTHENTICATED',surface='WORKER',action='SUMMARIZE')
    def test_007_download_held(self):self.check('HOLD_DRAFT_HOLD_SCAN_NOT_AUTHENTICATED',surface='DOWNLOAD',action='DOWNLOAD')
    def test_008_delete_viewer_held(self):self.check('HOLD_DRAFT_HOLD_ROLE',surface='DELETE',action='DELETE')
    def test_009_edit_tag_held(self):self.check('HOLD_DRAFT_HOLD_TAG_WRITE_RISK',surface='TAG',action='EDIT_TAGS')
    def test_010_false_claim_held(self):self.check('HOLD_ALLEGED_PERMISSION',alleged_permission=True)
    def test_011_claim_grant_true_held(self):self.check('HOLD_ALLEGED_PERMISSION',alleged_permission={'approved':True})
    def test_012_caller_none_claim_not_escalated(self):self.check()
    def test_013_unsupported_surface_held(self):self.check('HOLD_UNKNOWN_SURFACE',surface='BYPASS')
    def test_014_none_surface_held(self):self.check('HOLD_UNKNOWN_SURFACE',surface=None)
    def test_015_wrong_operation_for_search(self):self.check('HOLD_SURFACE_OPERATION_MISMATCH',surface='SEARCH',action='DELETE')
    def test_016_wrong_operation_for_delete(self):self.check('HOLD_SURFACE_OPERATION_MISMATCH',surface='DELETE',action='READ_CONTENT')
    def test_017_invalid_operation_type(self):self.check('HOLD_SURFACE_OPERATION_MISMATCH',action=None)
    def test_018_invalid_ticket(self):self.assertEqual(self.g.review(None,'WEB','VIEW_METADATA',now=TIME)['state'],'HOLD_TICKET_OR_CLOCK')
    def test_019_forged_nonce(self):self.check('HOLD_SESSION_BINDING',ticket=replace(self.ticket,nonce='f'*32))
    def test_020_forged_actor_id(self):self.check('HOLD_SESSION_BINDING',ticket=replace(self.ticket,actor_id='ACT-03'))
    def test_021_forged_doc_id(self):self.check('HOLD_SESSION_BINDING',ticket=replace(self.ticket,doc_id='DOC-doc999'))
    def test_022_forged_actor_epoch(self):self.check('HOLD_SESSION_BINDING',ticket=replace(self.ticket,actor_epoch=2))
    def test_023_forged_acl_epoch(self):self.check('HOLD_SESSION_BINDING',ticket=replace(self.ticket,acl_epoch=2))
    def test_024_forged_doc_version(self):self.check('HOLD_SESSION_BINDING',ticket=replace(self.ticket,document_version=2))
    def test_025_forged_policy_generation(self):self.check('HOLD_SESSION_BINDING',ticket=replace(self.ticket,policy_generation=2))
    def test_026_forged_expires(self):self.check('HOLD_EXPIRED_OR_FORGED_TICKET',ticket=replace(self.ticket,expires_at=9999))
    def test_027_wrong_nonce_shape(self):self.check('HOLD_EXPIRED_OR_FORGED_TICKET',ticket=replace(self.ticket,nonce='../abcdef'))
    def test_028_unknown_ticket_datatype(self):self.check('HOLD_EXPIRED_OR_FORGED_TICKET',ticket=replace(self.ticket,actor_epoch=True))
    def test_029_expired_at_boundary(self):self.check('HOLD_EXPIRED_OR_FORGED_TICKET',now=1300)
    def test_030_expired_after_boundary(self):self.check('HOLD_EXPIRED_OR_FORGED_TICKET',now=1301)
    def test_031_issued_in_future(self):self.check('HOLD_EXPIRED_OR_FORGED_TICKET',now=999)
    def test_032_clock_nan(self):self.check('HOLD_TICKET_OR_CLOCK',now=float('nan'))
    def test_033_clock_inf(self):self.check('HOLD_TICKET_OR_CLOCK',now=float('inf'))
    def test_034_clock_bool(self):self.check('HOLD_TICKET_OR_CLOCK',now=True)
    def test_035_clock_text(self):self.check('HOLD_TICKET_OR_CLOCK',now='1000')
    def test_036_acl_revoke_invalidates_ticket(self):
        self.g.simulate_acl_change('ACT-03',DOC,'ACT-01','VIEW_METADATA',grant=False)
        self.check('HOLD_STALE_ACL_OR_POLICY')
    def test_037_acl_revoke_refreshed_still_denied(self):
        self.g.simulate_acl_change('ACT-03',DOC,'ACT-01','VIEW_METADATA',grant=False)
        t=self.g.issue_offline_ticket('ACT-01',DOC,now=TIME)
        self.check('HOLD_DRAFT_HOLD_ACL',ticket=t)
    def test_038_acl_regrant_restores_draft_not_access(self):
        self.g.simulate_acl_change('ACT-03',DOC,'ACT-01','VIEW_METADATA',grant=False)
        self.g.simulate_acl_change('ACT-03',DOC,'ACT-01','VIEW_METADATA',grant=True)
        self.check('HOLD_STALE_ACL_OR_POLICY')
        t=self.g.issue_offline_ticket('ACT-01',DOC,now=TIME)
        self.check(ticket=t)
    def test_039_acl_revoke_one_operation_only(self):
        self.g.simulate_acl_change('ACT-03',DOC,'ACT-01','VIEW_METADATA',grant=False)
        t=self.g.issue_offline_ticket('ACT-01',DOC,now=TIME)
        self.check('HOLD_DRAFT_HOLD_ACL',ticket=t)
        self.check('DRAFT_MATCH_DENIED',ticket=t,surface='TAG',action='VIEW_TAGS')
    def test_040_acl_revocation_every_surface_invalidates(self):
        self.g.simulate_acl_change('ACT-03',DOC,'ACT-01','VIEW_METADATA',grant=False)
        for surface,operation in OPS.items():
            with self.subTest(surface=surface):
                self.check('HOLD_STALE_ACL_OR_POLICY',surface=surface,action=operation)
    def test_041_actor_disable_invalidates_all(self):
        self.g.simulate_disable_actor('ACT-01')
        for surface,operation in OPS.items():
            with self.subTest(surface=surface):
                self.check('HOLD_REVOKED_IDENTITY_OR_DOCUMENT',surface=surface,action=operation)
    def test_042_actor_disable_blocks_new_ticket(self):
        self.g.simulate_disable_actor('ACT-01')
        with self.assertRaises(ValueError):self.g.issue_offline_ticket('ACT-01',DOC,now=TIME)
    def test_043_actor_epoch_change_invalidates(self):
        self.g.simulate_actor_epoch_change('ACT-01')
        self.check('HOLD_STALE_ACL_OR_POLICY')
    def test_044_actor_epoch_fresh_ticket_draft(self):
        self.g.simulate_actor_epoch_change('ACT-01')
        self.check(ticket=self.g.issue_offline_ticket('ACT-01',DOC,now=TIME))
    def test_045_classification_change_invalidates(self):
        self.g.simulate_classification_change('ACT-03',DOC,DRAFT_LEVELS[1])
        self.check('HOLD_STALE_ACL_OR_POLICY')
    def test_046_confidential_fresh_ticket_held(self):
        self.g.simulate_classification_change('ACT-03',DOC,DRAFT_LEVELS[1])
        self.check('HOLD_DRAFT_HOLD_CONFIDENTIAL_APPROVAL',ticket=self.g.issue_offline_ticket('ACT-01',DOC,now=TIME))
    def test_047_restricted_fresh_ticket_held(self):
        self.g.simulate_classification_change('ACT-03',DOC,DRAFT_LEVELS[2])
        self.check('HOLD_DRAFT_HOLD_RESTRICTED_APPROVAL',ticket=self.g.issue_offline_ticket('ACT-01',DOC,now=TIME))
    def test_048_policy_rotation_invalidates(self):
        self.g.simulate_policy_rotation()
        self.check('HOLD_STALE_ACL_OR_POLICY')
    def test_049_policy_rotation_new_ticket_draft(self):
        self.g.simulate_policy_rotation()
        self.check(ticket=self.g.issue_offline_ticket('ACT-01',DOC,now=TIME))
    def test_050_document_retirement_invalidates(self):
        self.g.simulate_retire_document('ACT-03',DOC)
        self.check('HOLD_REVOKED_IDENTITY_OR_DOCUMENT')
    def test_051_document_retirement_new_ticket_denied(self):
        self.g.simulate_retire_document('ACT-03',DOC)
        with self.assertRaises(ValueError):self.g.issue_offline_ticket('ACT-01',DOC,now=TIME)
    def test_052_cross_department_ticket_denied(self):
        with self.assertRaises(ValueError):self.g.issue_offline_ticket('ACT-04',DOC,now=TIME)
    def test_053_nonexistent_document_ticket_denied(self):
        with self.assertRaises(ValueError):self.g.issue_offline_ticket('ACT-01','DOC-unknown',now=TIME)
    def test_054_unknown_actor_ticket_denied(self):
        with self.assertRaises(ValueError):self.g.issue_offline_ticket('ACT-99',DOC,now=TIME)
    def test_055_unknown_owner_rejected(self):
        with self.assertRaises(ValueError):self.g.install_test_document(replace(make_doc(),doc_id='DOC-another',owner='ACT-04'))
    def test_056_bad_classification_rejected(self):
        with self.assertRaises(ValueError):self.g.install_test_document(replace(make_doc(),doc_id='DOC-another',classification='PUBLIC'))
    def test_057_unapproved_enumerated_operation(self):
        with self.assertRaises(ValueError):self.g.simulate_acl_change('ACT-03',DOC,'ACT-01','EDIT_TAGS',grant=True)
    def test_058_non_manager_cannot_revoke(self):
        with self.assertRaises(ValueError):self.g.simulate_acl_change('ACT-02',DOC,'ACT-01','VIEW_METADATA',grant=False)
    def test_059_non_manager_cannot_grant(self):
        with self.assertRaises(ValueError):self.g.simulate_acl_change('ACT-01',DOC,'ACT-02','VIEW_TAGS',grant=True)
    def test_060_cross_department_grant_denied(self):
        with self.assertRaises(ValueError):self.g.simulate_acl_change('ACT-03',DOC,'ACT-04','VIEW_TAGS',grant=True)
    def test_061_owner_acl_revoke_denied(self):
        with self.assertRaises(ValueError):self.g.simulate_acl_change('ACT-03',DOC,'ACT-02','VIEW_METADATA',grant=False)
    def test_062_duplicate_grant_denied(self):
        with self.assertRaises(ValueError):self.g.simulate_acl_change('ACT-03',DOC,'ACT-01','VIEW_METADATA',grant=True)
    def test_063_absent_revocation_denied(self):
        with self.assertRaises(ValueError):self.g.simulate_acl_change('ACT-03',DOC,'ACT-02','VIEW_TAGS',grant=False)
    def test_064_wrong_grant_flag_denied(self):
        with self.assertRaises(ValueError):self.g.simulate_acl_change('ACT-03',DOC,'ACT-01','VIEW_METADATA',grant=1)
    def test_065_unapproved_classification_change_denied(self):
        with self.assertRaises(ValueError):self.g.simulate_classification_change('ACT-03',DOC,'OFFICIAL')
    def test_066_nonmanager_classification_denied(self):
        with self.assertRaises(ValueError):self.g.simulate_classification_change('ACT-01',DOC,DRAFT_LEVELS[1])
    def test_067_cross_department_classification_denied(self):
        with self.assertRaises(ValueError):self.g.simulate_classification_change('ACT-06',DOC,DRAFT_LEVELS[1])
    def test_068_nonmanager_retire_denied(self):
        with self.assertRaises(ValueError):self.g.simulate_retire_document('ACT-02',DOC)
    def test_069_draft_manager_delete_never_executed(self):
        t=self.g.issue_offline_ticket('ACT-03',DOC,now=TIME)
        effect=Mock()
        r=self.g.attempt_effect(t,'DELETE','DELETE',effect,now=TIME)
        check_denied(self,r)
        self.assertEqual(r['state'],'DRAFT_MATCH_DENIED')
        effect.assert_not_called()
    def test_070_draft_owner_metadata_never_executed(self):
        effect=Mock();r=self.g.attempt_effect(self.ticket,'WEB','VIEW_METADATA',effect,now=TIME)
        check_denied(self,r);effect.assert_not_called()
    def test_071_draft_upload_never_executed(self):
        t=self.g.issue_offline_ticket('ACT-02',DOC,now=TIME)
        effect=Mock();r=self.g.attempt_effect(t,'API','UPLOAD',effect,now=TIME)
        check_denied(self,r);effect.assert_not_called()
    def test_072_invalid_executor_denied(self):
        r=self.g.attempt_effect(self.ticket,'WEB','VIEW_METADATA',None,now=TIME)
        self.assertEqual(r['state'],'HOLD_EXECUTOR_NOT_CALLABLE');check_denied(self,r)
    def test_073_claimed_authority_cannot_run_executor(self):
        effect=Mock()
        r=self.g.attempt_effect(self.ticket,'WEB','VIEW_METADATA',effect,now=TIME,alleged_permission={'release':True})
        self.assertEqual(r['state'],'HOLD_ALLEGED_PERMISSION');effect.assert_not_called()
    def test_074_unknown_surface_cannot_run_executor(self):
        effect=Mock();r=self.g.attempt_effect(self.ticket,'UNSAFE','VIEW_METADATA',effect,now=TIME)
        self.assertEqual(r['state'],'HOLD_UNKNOWN_SURFACE');effect.assert_not_called()
    def test_075_simulator_has_no_document_bytes(self):
        cols=[x[1] for x in self.g.db.execute('PRAGMA table_info(documents)')]
        self.assertNotIn('content',cols)
        self.assertNotIn('content_sha256',cols)
    def test_076_t118_old_schema_gap_evidenced(self):
        with sqlite3.connect(':memory:') as db:
            db.execute('CREATE TABLE documents (id TEXT, department INTEGER, status TEXT)')
            r=inspect_t118_classification_gap(db)
        self.assertEqual(r['state'],'HOLD_T118_CLASSIFICATION_NOT_INTEGRATED');check_denied(self,r)
    def test_077_t118_new_names_not_business_approved(self):
        with sqlite3.connect(':memory:') as db:
            db.execute('CREATE TABLE documents (classification TEXT, classification_approval TEXT)')
            r=inspect_t118_classification_gap(db)
        self.assertEqual(r['state'],'HOLD_BUSINESS_APPROVAL');check_denied(self,r)
    def test_078_t118_bad_schema_hold(self):
        r=inspect_t118_classification_gap(None)
        self.assertEqual(r['state'],'HOLD_T118_SCHEMA_UNAVAILABLE')
    def test_079_exact_roster_count(self):
        self.assertEqual(self.g.db.execute('SELECT COUNT(*) FROM actors').fetchone()[0],42)
    def test_080_cross_department_actor_is_present_but_not_eligible(self):
        self.assertEqual(self.g.db.execute('SELECT COUNT(*) FROM actors WHERE department=2').fetchone()[0],3)
    def test_081_token_is_synthetic_not_encrypted(self):
        self.assertIsInstance(self.ticket,OfflineTicket)
        self.assertEqual(len(self.ticket.nonce),32)
    def test_082_session_expiry_5_minutes(self):
        self.assertEqual(self.ticket.expires_at-self.ticket.issued_at,300)
    def test_083_non_positive_clock_on_ticket(self):
        with self.assertRaises(ValueError):self.g.issue_offline_ticket('ACT-01',DOC,now=-1)
    def test_084_cross_document_ticket_injection(self):
        self.g.install_test_document(make_doc(document_id='DOC-other001'))
        self.check('HOLD_SESSION_BINDING',ticket=replace(self.ticket,doc_id='DOC-other001'))
    def test_085_expired_session_cannot_be_revived(self):
        self.check('HOLD_EXPIRED_OR_FORGED_TICKET',ticket=replace(self.ticket,issued_at=1000,expires_at=1300),now=1300)
    def test_086_duplicate_document_rejected(self):
        with self.assertRaises(sqlite3.IntegrityError):self.g.install_test_document(make_doc())
    def test_087_invalid_grants_rejected(self):
        with self.assertRaises(ValueError):self.g.install_test_document(replace(make_doc(),doc_id='DOC-other001',grants=(('ACT-04','VIEW_TAGS'),)))
    def test_088_invalid_doc_version_rejected(self):
        with self.assertRaises(ValueError):self.g.install_test_document(replace(make_doc(),doc_id='DOC-other001',version=2))
    def test_089_invalidate_current_ticket_after_acl_grant(self):
        self.g.simulate_acl_change('ACT-03',DOC,'ACT-02','VIEW_TAGS',grant=True)
        self.check('HOLD_STALE_ACL_OR_POLICY')
    def test_090_roster_unchanged_from_t141(self):
        for i in range(1,43):
            a=self.g._actor(f'ACT-{i:02d}')
            self.assertEqual((a.department,a.role),actor_slot(a.actor_id))
    def test_091_repository_schema_status_keeps_no_go(self):
        r=self.check()
        self.assertEqual(r['document_state'],'PENDING_SCAN')
    def test_092_all_eight_surfaces_enumerated(self):
        self.assertEqual(len(SURFACE_ACTIONS),8)
    def test_093_stale_acl_epoch_is_never_silently_renewed(self):
        self.g.simulate_acl_change('ACT-03',DOC,'ACT-01','VIEW_TAGS',grant=False)
        self.check('HOLD_STALE_ACL_OR_POLICY')
        self.check('HOLD_STALE_ACL_OR_POLICY')
    def test_094_role_escalation_via_claim_blocked(self):
        self.check('HOLD_ALLEGED_PERMISSION',alleged_permission={'role':'DEPARTMENT_MANAGER'})
    def test_095_grant_revoke_cycle_invalidates_first_ticket(self):
        self.g.simulate_acl_change('ACT-03',DOC,'ACT-01','VIEW_TAGS',grant=False)
        self.g.simulate_acl_change('ACT-03',DOC,'ACT-01','VIEW_TAGS',grant=True)
        self.check('HOLD_STALE_ACL_OR_POLICY')
    def test_096_no_production_approver_in_schema(self):
        columns=[x[1] for x in self.g.db.execute('PRAGMA table_info(policy)')]
        self.assertNotIn('business_owner_approved',columns)


class PersistentCrossSurfaceTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.file=Path(self.temp.name)/'policy.sqlite3'
        self.g=OfflineCrossSurfaceGuard(self.file)
        self.addCleanup(lambda: self.g.close())
        self.g.install_test_document(make_doc())
        self.ticket=self.g.issue_offline_ticket('ACT-01',DOC,now=TIME)

    def test_097_restart_preserves_revocation(self):
        self.g.simulate_acl_change('ACT-03',DOC,'ACT-01','VIEW_METADATA',grant=False)
        self.g.close()
        self.g=OfflineCrossSurfaceGuard(self.file)
        r=self.g.review(self.ticket,'WEB','VIEW_METADATA',now=TIME)
        self.assertEqual(r['state'],'HOLD_STALE_ACL_OR_POLICY');check_denied(self,r)
    def test_098_restart_refresh_respects_revocation(self):
        self.g.simulate_acl_change('ACT-03',DOC,'ACT-01','VIEW_METADATA',grant=False)
        self.g.close();self.g=OfflineCrossSurfaceGuard(self.file)
        t=self.g.issue_offline_ticket('ACT-01',DOC,now=TIME)
        r=self.g.review(t,'WEB','VIEW_METADATA',now=TIME)
        self.assertEqual(r['state'],'HOLD_DRAFT_HOLD_ACL');check_denied(self,r)
    def test_099_restart_no_revocation_still_denies_effect(self):
        self.g.close();self.g=OfflineCrossSurfaceGuard(self.file)
        r=self.g.review(self.ticket,'WEB','VIEW_METADATA',now=TIME)
        self.assertEqual(r['state'],'DRAFT_MATCH_DENIED');check_denied(self,r)
    def test_100_disk_permissions_strict(self):
        self.assertEqual(self.file.stat().st_mode & 0o777,0o600)
    def test_101_symlink_file_refused(self):
        self.g.close();self.file.unlink()
        self.file.symlink_to('/etc/passwd')
        with self.assertRaises(ValueError):OfflineCrossSurfaceGuard(self.file)
    def test_102_world_readable_file_refused(self):
        self.g.close();os.chmod(self.file,0o644)
        with self.assertRaises(ValueError):OfflineCrossSurfaceGuard(self.file)
    def test_103_hardlinked_file_refused(self):
        self.g.close();other=self.file.with_name('other');os.link(self.file,other)
        with self.assertRaises(ValueError):OfflineCrossSurfaceGuard(self.file)
    def test_104_restart_actor_disable_holds(self):
        self.g.simulate_disable_actor('ACT-01')
        self.g.close();self.g=OfflineCrossSurfaceGuard(self.file)
        r=self.g.review(self.ticket,'API','VIEW_METADATA',now=TIME)
        self.assertEqual(r['state'],'HOLD_REVOKED_IDENTITY_OR_DOCUMENT');check_denied(self,r)
    def test_105_restart_policy_change_holds(self):
        self.g.simulate_policy_rotation()
        self.g.close();self.g=OfflineCrossSurfaceGuard(self.file)
        r=self.g.review(self.ticket,'TAG','VIEW_TAGS',now=TIME)
        self.assertEqual(r['state'],'HOLD_STALE_ACL_OR_POLICY');check_denied(self,r)
    def test_106_restart_retirement_holds(self):
        self.g.simulate_retire_document('ACT-03',DOC)
        self.g.close();self.g=OfflineCrossSurfaceGuard(self.file)
        r=self.g.review(self.ticket,'DELETE','DELETE',now=TIME)
        self.assertEqual(r['state'],'HOLD_REVOKED_IDENTITY_OR_DOCUMENT');check_denied(self,r)


class Matrix(unittest.TestCase):
    """42 persons x 8 surfaces x 3 draft labels = 1008 independent tests."""
    pass


def _scenario(i, surface, classification):
    def test(self):
        guard=OfflineCrossSurfaceGuard()
        try:
            dept=(i-1)//3+1
            doc=make_doc(dept,classification)
            guard.install_test_document(doc)
            ticket=guard.issue_offline_ticket(f'ACT-{i:02d}',DOC,now=TIME)
            r=guard.review(ticket,surface,OPS[surface],now=TIME)
            check_denied(self,r)
            if classification!='T141_DRAFT_INTERNAL':
                expected=('HOLD_DRAFT_HOLD_CONFIDENTIAL_APPROVAL' if classification==DRAFT_LEVELS[1]
                          else 'HOLD_DRAFT_HOLD_RESTRICTED_APPROVAL')
                self.assertEqual(r['state'],expected)
            if r['state']=='DRAFT_MATCH_DENIED':
                self.assertTrue(r['provisional_policy_match'])
            else:
                self.assertFalse(r['provisional_policy_match'])
        finally:
            guard.close()
    return test


for i in range(1,43):
    for surface in OPS:
        for j,classification in enumerate(DRAFT_LEVELS):
            name=f'test_200_matrix_actor{i:02d}_{surface.lower()}_{j}'
            setattr(Matrix,name,_scenario(i,surface,classification))


if __name__=='__main__':
    unittest.main()
