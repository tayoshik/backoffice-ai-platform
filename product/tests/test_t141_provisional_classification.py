"""T141 offline-only ABAC draft: actual 42 x 3 x 7 synthetic test matrix.

No synthetic authorization decision grants a real access or document release.
"""
import unittest
from dataclasses import replace
from unittest.mock import Mock

from boai.provisional_classification import (
    DEPARTMENTS, ROLES, DRAFT_LEVELS, OPERATIONS, READ_PERMISSIONS,
    Actor, Document, DecisionContext, actor_slot, decide, remove_grant,
    attempt_effect, audit_t118_schema,
)

ACTIONS=('VIEW_METADATA','UPLOAD','DELETE','READ_CONTENT','EDIT_TAGS','SEARCH','SUMMARIZE')


def roster_actor(index, *, active=True):
    return Actor(actor_id=f'ACT-{index:02d}',department=(index-1)//3+1,
                 role=ROLES[(index-1)%3],active=active)


def fixture(index=1,classification='T141_DRAFT_INTERNAL'):
    actor=roster_actor(index)
    dept=actor.department
    owner=f'ACT-{(dept-1)*3+2:02d}'  # T118 registrar for this department
    viewer=f'ACT-{(dept-1)*3+1:02d}'
    doc=Document(doc_id='DOC-doc001',department=dept,owner=owner,
                 classification=classification,
                 grants=((viewer,'VIEW_METADATA'),(viewer,'VIEW_TAGS')))
    context=DecisionContext(document_version=doc.version,acl_epoch=doc.acl_epoch,
                            actor_epoch=actor.epoch)
    return actor,doc,context


def check_contract(case, result, expected):
    case.assertEqual(result['state'],expected,result)
    for key in ('authorization_granted','business_policy_approved',
                'classification_canonical','publisher_attested',
                'defender_verified_clean','document_release_authorized',
                'search_index_authorized','summarization_authorized'):
        case.assertIs(result[key],False, (expected,key))
    case.assertEqual(result['document_state'],'PENDING_SCAN')
    case.assertEqual(result['release'],'NO_GO')
    case.assertEqual(result['policy_scope'],'OFFLINE_SYNTHETIC_UNAPPROVED')
    case.assertEqual(result['provisional_policy_match'],expected=='POLICY_MATCH_DRAFT_ONLY')


class T141Tests(unittest.TestCase):
    def setUp(self):
        self.actor,self.doc,self.ctx=fixture()

    def run_case(self,expected,action='VIEW_METADATA'):
        result=decide(self.actor,self.doc,action,context=self.ctx)
        check_contract(self,result,expected)
        return result

    def test_001_departments_14_exact(self):
        self.assertEqual(len(DEPARTMENTS),14)
        self.assertEqual(len(set(DEPARTMENTS)),14)
    def test_002_roles_3_exact(self):
        self.assertEqual(ROLES,('VIEWER','REGISTRAR','DEPARTMENT_MANAGER'))
    def test_003_frozen_roster_42(self):
        self.assertEqual(len({actor_slot(f'ACT-{i:02d}') for i in range(1,43)}),42)
    def test_004_invalid_actor_name(self):
        self.assertIsNone(actor_slot('ACT-99'))
        self.assertIsNone(actor_slot('act-01'))
    def test_005_unknown_actor_type(self):
        self.assertIsNone(actor_slot(None))
    def test_006_unknown_actor_hold(self):
        self.actor=replace(self.actor,actor_id='bad');self.run_case('HOLD_INVALID_ACTOR')
    def test_007_role_claim_forged(self):
        self.actor=replace(self.actor,role='DEPARTMENT_MANAGER');self.run_case('HOLD_INVALID_ACTOR')
    def test_008_department_claim_forged(self):
        self.actor=replace(self.actor,department=2);self.run_case('HOLD_INVALID_ACTOR')
    def test_009_disabled_actor(self):
        self.actor=replace(self.actor,active=False);self.run_case('HOLD_INACTIVE_ACTOR')
    def test_010_unrecognized_identity_provenance(self):
        self.actor=replace(self.actor,identity_source='ENTRA_VERIFIED');self.run_case('HOLD_INVALID_ACTOR')
    def test_011_boolean_actor_epoch(self):
        self.actor=replace(self.actor,epoch=True);self.run_case('HOLD_INVALID_ACTOR')
    def test_012_unregistered_operation(self):
        self.run_case('HOLD_UNKNOWN_OPERATION','RELEASE_DOCUMENT')
    def test_013_none_operation(self):
        self.run_case('HOLD_UNKNOWN_OPERATION',None)
    def test_014_unregistered_document_type(self):
        self.doc='not-a-doc';self.run_case('HOLD_INVALID_DOCUMENT')
    def test_015_bad_document_id(self):
        self.doc=replace(self.doc,doc_id='../private');self.run_case('HOLD_INVALID_DOCUMENT')
    def test_016_wrong_owner_department(self):
        self.doc=replace(self.doc,owner='ACT-05');self.run_case('HOLD_INVALID_DOCUMENT')
    def test_017_unrecognized_classification(self):
        self.doc=replace(self.doc,classification='PUBLIC');self.run_case('HOLD_INVALID_DOCUMENT')
    def test_018_no_t35_auto_mapping(self):
        self.doc=replace(self.doc,classification='T35-CONFIDENTIAL');self.run_case('HOLD_INVALID_DOCUMENT')
    def test_019_unapproved_source_state(self):
        self.doc=replace(self.doc,source_state='CLEARED');self.run_case('HOLD_INVALID_DOCUMENT')
    def test_020_active_status_claim_bad(self):
        self.doc=replace(self.doc,source_state='PUBLISHED');self.run_case('HOLD_INVALID_DOCUMENT')
    def test_021_bool_doc_version(self):
        self.doc=replace(self.doc,version=True);self.run_case('HOLD_INVALID_DOCUMENT')
    def test_022_zero_acl_epoch(self):
        self.doc=replace(self.doc,acl_epoch=0);self.run_case('HOLD_INVALID_DOCUMENT')
    def test_023_wrong_grant_structure(self):
        self.doc=replace(self.doc,grants=[('ACT-01','VIEW_METADATA')]);self.run_case('HOLD_INVALID_DOCUMENT')
    def test_024_duplicate_grant_holds(self):
        self.doc=replace(self.doc,grants=self.doc.grants+self.doc.grants);self.run_case('HOLD_INVALID_DOCUMENT')
    def test_025_cross_department_grant_holds(self):
        self.doc=replace(self.doc,grants=(('ACT-04','VIEW_METADATA'),));self.run_case('HOLD_INVALID_DOCUMENT')
    def test_026_tag_write_grant_holds(self):
        self.doc=replace(self.doc,grants=(('ACT-01','EDIT_TAGS'),));self.run_case('HOLD_INVALID_DOCUMENT')
    def test_027_search_grant_holds(self):
        self.doc=replace(self.doc,grants=(('ACT-01','SEARCH'),));self.run_case('HOLD_INVALID_DOCUMENT')
    def test_028_invalid_context(self):
        self.ctx=None;self.run_case('HOLD_CONTEXT')
    def test_029_old_policy_version(self):
        self.ctx=replace(self.ctx,policy_revision=0);self.run_case('HOLD_STALE_OR_FORGED_CONTEXT')
    def test_030_future_policy_version(self):
        self.ctx=replace(self.ctx,policy_revision=2);self.run_case('HOLD_STALE_OR_FORGED_CONTEXT')
    def test_031_wrong_document_version(self):
        self.ctx=replace(self.ctx,document_version=100);self.run_case('HOLD_STALE_OR_FORGED_CONTEXT')
    def test_032_wrong_acl_epoch(self):
        self.ctx=replace(self.ctx,acl_epoch=999);self.run_case('HOLD_STALE_OR_FORGED_CONTEXT')
    def test_033_wrong_actor_epoch(self):
        self.ctx=replace(self.ctx,actor_epoch=0);self.run_case('HOLD_STALE_OR_FORGED_CONTEXT')
    def test_034_claimed_classification_approval(self):
        self.ctx=replace(self.ctx,business_approval='APPROVED');self.run_case('HOLD_STALE_OR_FORGED_CONTEXT')
    def test_035_claimed_azure_scan(self):
        self.ctx=replace(self.ctx,scan_attested=True);self.run_case('HOLD_STALE_OR_FORGED_CONTEXT')
    def test_036_untrusted_policy_source(self):
        self.ctx=replace(self.ctx,classification_source='CANONICAL');self.run_case('HOLD_STALE_OR_FORGED_CONTEXT')
    def test_037_viewer_acl_revoked(self):
        self.doc=remove_grant(self.doc,'ACT-01','VIEW_METADATA')
        self.ctx=replace(self.ctx,acl_epoch=self.doc.acl_epoch)
        self.run_case('HOLD_ACL')
    def test_038_revocation_stale_context(self):
        self.doc=remove_grant(self.doc,'ACT-01','VIEW_METADATA')
        self.run_case('HOLD_STALE_OR_FORGED_CONTEXT')
    def test_039_revocation_increments_epoch(self):
        revoked=remove_grant(self.doc,'ACT-01','VIEW_METADATA')
        self.assertEqual(revoked.acl_epoch,self.doc.acl_epoch+1)
        self.assertIn(('ACT-01','VIEW_METADATA'),self.doc.grants)
    def test_040_unapproved_revoke_action_denied(self):
        with self.assertRaises(ValueError): remove_grant(self.doc,'ACT-01','EDIT_TAGS')
    def test_041_absent_revoke_rejected(self):
        with self.assertRaises(ValueError): remove_grant(self.doc,'ACT-03','VIEW_METADATA')
    def test_042_read_and_tag_read_acl_separate(self):
        self.doc=remove_grant(self.doc,'ACT-01','VIEW_TAGS')
        self.ctx=replace(self.ctx,acl_epoch=self.doc.acl_epoch)
        self.run_case('HOLD_ACL','VIEW_TAGS')
        self.run_case('POLICY_MATCH_DRAFT_ONLY','VIEW_METADATA')
    def test_043_owner_can_view_draft_internal_metadata(self):
        self.actor,self.doc,self.ctx=fixture(2)
        self.run_case('POLICY_MATCH_DRAFT_ONLY','VIEW_METADATA')
    def test_044_manager_cannot_override_confidential(self):
        self.actor,self.doc,self.ctx=fixture(3,'T141_DRAFT_CONFIDENTIAL')
        self.run_case('HOLD_CONFIDENTIAL_APPROVAL')
    def test_045_manager_cannot_override_restricted(self):
        self.actor,self.doc,self.ctx=fixture(3,'T141_DRAFT_RESTRICTED')
        self.run_case('HOLD_RESTRICTED_APPROVAL')
    def test_046_intra_department_no_acl(self):
        self.doc=replace(self.doc,grants=())
        self.run_case('HOLD_ACL')
    def test_047_manager_internal_metadata(self):
        self.actor,self.doc,self.ctx=fixture(3)
        self.run_case('POLICY_MATCH_DRAFT_ONLY')
    def test_048_claimed_approval_cannot_call_executor(self):
        executor=Mock()
        check_contract(self,attempt_effect(self.actor,self.doc,'VIEW_METADATA',executor,
                      context=self.ctx,claimed_approval={'signed':'trusted'}),'HOLD_FORGED_APPROVAL')
        executor.assert_not_called()
    def test_049_unapproved_action_is_inert(self):
        for op in OPERATIONS:
            executor=Mock()
            result=attempt_effect(self.actor,self.doc,op,executor,context=self.ctx)
            self.assertFalse(result['authorization_granted'])
            executor.assert_not_called()
    def test_050_invalid_executor(self):
        self.run_case('POLICY_MATCH_DRAFT_ONLY')
        r=attempt_effect(self.actor,self.doc,'VIEW_METADATA',None,context=self.ctx)
        check_contract(self,r,'HOLD_EXECUTOR')
    def test_051_t118_columns_not_integrated(self):
        columns=('id','department','owner','filename','status','version','content_sha256')
        check_contract(self,audit_t118_schema(columns),'HOLD_T118_CLASSIFICATION_NOT_INTEGRATED')
    def test_052_schema_fields_do_not_attest_business(self):
        check_contract(self,audit_t118_schema(['classification','classification_approval']), 'HOLD_BUSINESS_APPROVAL')
    def test_053_schema_false_input(self):
        check_contract(self,audit_t118_schema(None),'HOLD_SCHEMA_INPUT')
    def test_054_no_real_scan_state_in_policy(self):
        self.assertEqual(self.doc.source_state,'PENDING_SCAN')
        self.run_case('HOLD_SCAN_NOT_AUTHENTICATED','READ_CONTENT')
    def test_055_classes_are_explicitly_draft(self):
        self.assertEqual(len(DRAFT_LEVELS),3)
        self.assertTrue(all('DRAFT' in x for x in DRAFT_LEVELS))
    def test_056_operations_are_distinct(self):
        self.assertEqual(len(set(OPERATIONS)),10)
    def test_057_bool_approval_forgery(self):
        self.ctx=replace(self.ctx,business_approval=True)
        self.run_case('HOLD_STALE_OR_FORGED_CONTEXT')
    def test_058_role_replaced_by_string_subclass(self):
        self.actor=replace(self.actor,role='SUPERADMIN')
        self.run_case('HOLD_INVALID_ACTOR')
    def test_059_inactive_manager_denied(self):
        self.actor,self.doc,self.ctx=fixture(3)
        self.actor=replace(self.actor,active=False)
        self.run_case('HOLD_INACTIVE_ACTOR')
    def test_060_corrupt_department_type(self):
        self.doc=replace(self.doc,department=True)
        self.run_case('HOLD_INVALID_DOCUMENT')


def _matrix_test(i,cls,op):
    def test(self):
        actor,doc,ctx=fixture(i,cls)
        if cls == 'T141_DRAFT_RESTRICTED':
            expected='HOLD_RESTRICTED_APPROVAL'
        elif cls == 'T141_DRAFT_CONFIDENTIAL':
            expected='HOLD_CONFIDENTIAL_APPROVAL'
        elif op=='EDIT_TAGS':
            expected='HOLD_TAG_WRITE_RISK'
        elif op in ('READ_CONTENT','SEARCH','SUMMARIZE'):
            expected='HOLD_SCAN_NOT_AUTHENTICATED'
        elif op=='UPLOAD' and actor.role=='VIEWER':
            expected='HOLD_ROLE'
        elif op=='DELETE' and actor.role!='DEPARTMENT_MANAGER':
            expected='HOLD_ROLE'
        else:
            expected='POLICY_MATCH_DRAFT_ONLY'
        check_contract(self,decide(actor,doc,op,context=ctx),expected)
    return test


count=0
for index in range(1,43):
    for level in DRAFT_LEVELS:
        for action in ACTIONS:
            count+=1
            name=f'test_matrix_{count:04d}_actor{index:02d}_{level.removeprefix("T141_DRAFT_").lower()}_{action.lower()}'
            setattr(T141Tests,name,_matrix_test(index,level,action))


def _cross_test(i):
    def test(self):
        actor,_,_=fixture(i)
        next_department=actor.department%14+1
        owner=f'ACT-{(next_department-1)*3+2:02d}'
        doc=Document(doc_id='DOC-doc001',department=next_department,owner=owner,
                     classification='T141_DRAFT_INTERNAL')
        ctx=DecisionContext(document_version=doc.version,acl_epoch=doc.acl_epoch,
                            actor_epoch=actor.epoch)
        check_contract(self,decide(actor,doc,'VIEW_METADATA',context=ctx),'HOLD_CROSS_DEPARTMENT')
    return test

for index in range(1,43):
    setattr(T141Tests,f'test_crossdept_actor{index:02d}',_cross_test(index))

if __name__=='__main__':
    unittest.main()
