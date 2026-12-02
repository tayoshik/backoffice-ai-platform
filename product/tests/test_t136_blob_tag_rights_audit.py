"""T136 standalone synthetic Blob tag rights, credential and ETag tests."""
import copy
import dataclasses
import unittest
from boai.blob_tag_rights_audit import (TagRightsPolicy, audit_tag_rights,
    audit_quarantine_hcl, OWNER, CONTRIBUTOR, READER, TAG_WRITE, BLOB_WRITE,
    USER_DELEGATION, LIST_KEYS)

SUB='11111111-1111-4111-8111-111111111111'
ACCOUNT=f'/subscriptions/{SUB}/resourceGroups/rg1/providers/Microsoft.Storage/storageAccounts/blobacct1'
Q=ACCOUNT+'/blobServices/default/containers/quarantine'
MG='/providers/Microsoft.Management/managementGroups/mg-synthetic'
API='22222222-2222-4222-8222-222222222222'
WORKER='33333333-3333-4333-8333-333333333333'
SCANNER='44444444-4444-4444-8444-444444444444'
AUDITOR='55555555-5555-4555-8555-555555555555'
OTHER='66666666-6666-4666-8666-666666666666'
HCL='''resource "azurerm_role_assignment" "api_blob_contributor" {
  scope = azurerm_storage_container.quarantine.id
  role_definition_name = "Storage Blob Data Contributor"
  principal_id = azurerm_user_assigned_identity.api.principal_id
}
'''

def baseline():
    policy=TagRightsPolicy(ACCOUNT,Q,(MG,),API,WORKER,SCANNER,AUDITOR)
    identities={'uploader':API,'worker':WORKER,'scanner':SCANNER,'auditor':AUDITOR}
    roles=[{'id':OWNER,'roleType':'BuiltInRole','actions':[],'dataActions':[TAG_WRITE,BLOB_WRITE], 'notActions':[], 'notDataActions':[]},
           {'id':READER,'roleType':'BuiltInRole','actions':[],'dataActions':['Microsoft.Storage/storageAccounts/blobServices/containers/blobs/read'],'notActions':[], 'notDataActions':[]},
           {'id':CONTRIBUTOR,'roleType':'BuiltInRole','actions':[],'dataActions':[BLOB_WRITE],'notActions':[], 'notDataActions':[]}]
    grants=[{'principalId':actor,'scope':Q,'roleDefinitionId':role,'condition':None,'delegatedManagedIdentityResourceId':None}
            for actor,role in ((SCANNER,OWNER),(WORKER,READER),(AUDITOR,READER),(API,READER))]
    snapshot={'mode':'OFFLINE_SYNTHETIC','export_complete':True,
       'scope_coverage':[{'scope':x,'complete':True} for x in policy.scopes],
       'principals':{k:{'objectId':v,'principalType':'ServicePrincipal'} for k,v in identities.items()},
       'role_definitions':roles,'role_assignments':grants,
       'storage_settings':{'allowSharedKeyAccess':False,'allowBlobPublicAccess':False,
           'serviceSasBlocked':True,'accountSasBlocked':True,'userDelegationSasReviewed':True,
           'tagSetChangesBlobEtag':False},
       'unresolved_access':{'groups':[],'pim':[],'deny':[],'delegation':[],
           'external_sas':[],'conditional_assignments':[]},
       'observation':{'tagResult':'No threats found','etagBefore':'"0xABCDEF0123456789"',
           'etagAfter':'"0xABCDEF0123456789"','sourceHashBefore':'a'*64,'sourceHashAfter':'a'*64}}
    return policy,snapshot

class TagRightsTests(unittest.TestCase):
    def setUp(self):self.policy,self.snapshot=baseline()
    def check(self,expected):
        result=audit_tag_rights(self.policy,self.snapshot)
        self.assertEqual(result['state'],expected,result)
        for name in ('publisher_attested','defender_verified_clean','document_release_authorized',
                     'azure_environment_verified','tags_immutable','etag_proves_tag_integrity'):
            self.assertIs(result[name],False,(expected,name,result))
        self.assertEqual(result['document_state'],'PENDING_SCAN')
        return result
    def test_001_compliant_post_upload_fixture_is_only_unattested(self):
        self.check('STATIC_TAG_RIGHTS_CONSISTENT_UNATTESTED')
    def test_002_matching_etag_does_not_prove_tags(self):
        self.assertFalse(self.check('STATIC_TAG_RIGHTS_CONSISTENT_UNATTESTED')['etag_proves_tag_integrity'])
    def test_003_tag_can_be_mutated_without_changing_etag(self):
        self.assertFalse(self.check('STATIC_TAG_RIGHTS_CONSISTENT_UNATTESTED')['tags_immutable'])
    def test_004_shared_key_off_user_delegation_is_still_separate(self):
        self.snapshot['storage_settings']['userDelegationSasReviewed']=False
        self.check('HOLD_CREDENTIAL_SETTINGS')
    def test_005_terraform_current_api_contributor_is_risk(self):
        self.assertEqual(audit_quarantine_hcl(HCL)['state'],'HOLD_DESIGN_CONTENT_WRITER')
    def test_006_hcl_missing_is_not_safe(self):
        self.assertEqual(audit_quarantine_hcl('')['state'],'HOLD_TERRAFORM_UNRECOGNIZED')
    def test_007_hcl_wrong_scope_not_safe(self):
        self.assertEqual(audit_quarantine_hcl(HCL.replace('quarantine.id','processed.id'))['state'],'HOLD_TERRAFORM_UNRECOGNIZED')
    def test_008_no_pinned_policy(self):
        self.policy=None;self.check('HOLD_POLICY')
    def test_009_no_snapshot(self):
        self.snapshot=None;self.check('HOLD_SNAPSHOT')
    def test_010_missing_snapshot_column(self):
        del self.snapshot['observation'];self.check('HOLD_SNAPSHOT')
    def test_011_extra_snapshot_column(self):
        self.snapshot['verified']=True;self.check('HOLD_SNAPSHOT')
    def test_012_provenance_spoofed(self):
        self.snapshot['mode']='LIVE_VERIFIED';self.check('HOLD_PROVENANCE')
    def test_013_incomplete_export(self):
        self.snapshot['export_complete']=False;self.check('HOLD_PROVENANCE')
    def test_014_ancestor_missing(self):
        self.snapshot['scope_coverage'].pop(0);self.check('HOLD_SCOPE')
    def test_015_ancestor_duplicate(self):
        self.snapshot['scope_coverage'][-1]['scope']=self.snapshot['scope_coverage'][0]['scope'];self.check('HOLD_SCOPE')
    def test_016_ancestor_not_complete(self):
        self.snapshot['scope_coverage'][0]['complete']=False;self.check('HOLD_SCOPE')
    def test_017_wrong_principal_id(self):
        self.snapshot['principals']['scanner']['objectId']=OTHER;self.check('HOLD_PRINCIPALS')
    def test_018_wrong_principal_type(self):
        self.snapshot['principals']['scanner']['principalType']='User';self.check('HOLD_PRINCIPALS')
    def test_019_missing_scanner(self):
        del self.snapshot['principals']['scanner'];self.check('HOLD_PRINCIPALS')
    def test_020_nonempty_groups(self):
        self.snapshot['unresolved_access']['groups']=[OTHER];self.check('HOLD_UNRESOLVED')
    def test_021_nonempty_pim(self):
        self.snapshot['unresolved_access']['pim']=[OTHER];self.check('HOLD_UNRESOLVED')
    def test_022_nonempty_delegation(self):
        self.snapshot['unresolved_access']['delegation']=[OTHER];self.check('HOLD_UNRESOLVED')
    def test_023_external_sas_in_inventory(self):
        self.snapshot['unresolved_access']['external_sas']=['t'];self.check('HOLD_UNRESOLVED')
    def test_024_conditional_role_unknown(self):
        self.snapshot['unresolved_access']['conditional_assignments']=[OTHER];self.check('HOLD_UNRESOLVED')
    def test_025_deny_assignment_unknown(self):
        self.snapshot['unresolved_access']['deny']=[OTHER];self.check('HOLD_UNRESOLVED')
    def test_026_shared_key_enabled(self):
        self.snapshot['storage_settings']['allowSharedKeyAccess']=True;self.check('HOLD_CREDENTIAL_SETTINGS')
    def test_027_account_sas_not_blocked(self):
        self.snapshot['storage_settings']['accountSasBlocked']=False;self.check('HOLD_CREDENTIAL_SETTINGS')
    def test_028_service_sas_not_blocked(self):
        self.snapshot['storage_settings']['serviceSasBlocked']=False;self.check('HOLD_CREDENTIAL_SETTINGS')
    def test_029_public_blobs_enabled(self):
        self.snapshot['storage_settings']['allowBlobPublicAccess']=True;self.check('HOLD_CREDENTIAL_SETTINGS')
    def test_030_tag_write_falsely_claimed_to_change_etag(self):
        self.snapshot['storage_settings']['tagSetChangesBlobEtag']=True;self.check('HOLD_CREDENTIAL_SETTINGS')
    def test_031_malicious_tag(self):
        self.snapshot['observation']['tagResult']='Malicious';self.check('HOLD_TAG_RESULT')
    def test_032_error_tag(self):
        self.snapshot['observation']['tagResult']='Error';self.check('HOLD_TAG_RESULT')
    def test_033_unknown_tag(self):
        self.snapshot['observation']['tagResult']='Clean';self.check('HOLD_TAG_RESULT')
    def test_034_source_digest_changed(self):
        self.snapshot['observation']['sourceHashAfter']='b'*64;self.check('HOLD_SOURCE')
    def test_035_etag_changed(self):
        self.snapshot['observation']['etagAfter']='0x1234567890abcdef';self.check('HOLD_SOURCE')
    def test_036_etag_unchanged_even_after_tag_mutation_still_unattested(self):
        self.snapshot['observation']['etagBefore']='0xABCDEF0123456789'
        self.snapshot['observation']['etagAfter']='0xabcdef0123456789'
        self.check('STATIC_TAG_RIGHTS_CONSISTENT_UNATTESTED')
    def test_037_no_roles(self):
        self.snapshot['role_definitions']=[];self.check('HOLD_ROLES')
    def test_038_missing_role_definition(self):
        self.snapshot['role_definitions'].pop(0);self.check('HOLD_UNRESOLVED_ROLE')
    def test_039_duplicate_role_definition(self):
        self.snapshot['role_definitions'].append(copy.deepcopy(self.snapshot['role_definitions'][0]));self.check('HOLD_ROLES')
    def test_040_custom_scanner_role(self):
        self.snapshot['role_definitions'][0]['roleType']='CustomRole';self.check('HOLD_CUSTOM_ROLE')
    def test_041_unexpected_tag_write_on_reader(self):
        self.snapshot['role_definitions'][1]['dataActions'].append(TAG_WRITE);self.check('HOLD_ROLE_DEFINITION')
    def test_042_unexpected_blob_write_on_reader(self):
        self.snapshot['role_definitions'][1]['dataActions'].append(BLOB_WRITE);self.check('HOLD_ROLE_DEFINITION')
    def test_043_owner_def_missing_tags_write(self):
        self.snapshot['role_definitions'][0]['dataActions']=[BLOB_WRITE];self.check('HOLD_ROLE_DEFINITION')
    def test_044_owner_unexpected_wrong_principal(self):
        self.snapshot['role_assignments'][0]['principalId']=OTHER;self.check('HOLD_UNTRUSTED_TAG_WRITER')
    def test_045_api_data_contributor_instead_of_reader(self):
        self.snapshot['role_assignments'][3]['roleDefinitionId']=CONTRIBUTOR;self.check('HOLD_QUARANTINE_CONTENT_WRITER')
    def test_046_worker_data_contributor(self):
        self.snapshot['role_assignments'][1]['roleDefinitionId']=CONTRIBUTOR;self.check('HOLD_QUARANTINE_CONTENT_WRITER')
    def test_047_custom_tags_write_grant_rejected(self):
        custom={'id':'77777777-7777-4777-8777-777777777777','roleType':'CustomRole','actions':[],
                'dataActions':[TAG_WRITE],'notActions':[],'notDataActions':[]}
        self.snapshot['role_definitions'].append(custom)
        self.snapshot['role_assignments'].append(dict(self.snapshot['role_assignments'][3],roleDefinitionId=custom['id']))
        self.check('HOLD_CUSTOM_ROLE')
    def test_048_inherited_account_scope_scanner(self):
        self.snapshot['role_assignments'][0]['scope']=ACCOUNT;self.check('HOLD_INHERITED_GRANT')
    def test_049_management_group_owner(self):
        self.snapshot['role_assignments'].append(dict(self.snapshot['role_assignments'][0],scope=MG,principalId=OTHER))
        self.check('HOLD_UNTRUSTED_TAG_WRITER')
    def test_050_unapproved_reader_principal(self):
        self.snapshot['role_assignments'].append(dict(self.snapshot['role_assignments'][3],principalId=OTHER))
        self.check('HOLD_UNAPPROVED_GRANT')
    def test_051_duplicate_assignment(self):
        self.snapshot['role_assignments'].append(dict(self.snapshot['role_assignments'][0]));self.check('HOLD_DUPLICATE')
    def test_052_missing_worker_grant(self):
        self.snapshot['role_assignments'].pop(1);self.check('HOLD_MISSING_GRANT')
    def test_053_condition_present(self):
        self.snapshot['role_assignments'][0]['condition']='true';self.check('HOLD_CONDITION')
    def test_054_delegated_identity(self):
        self.snapshot['role_assignments'][0]['delegatedManagedIdentityResourceId']=Q;self.check('HOLD_CONDITION')
    def test_055_role_assignments_outside_coverage(self):
        self.snapshot['role_assignments'][0]['scope']=ACCOUNT.replace('rg1','rg2');self.check('HOLD_SCOPE')
    def test_056_role_invalid_type(self):
        self.snapshot['role_assignments'][0]['principalId']=None;self.check('HOLD_ASSIGNMENT')
    def test_057_role_unknown_id(self):
        self.snapshot['role_assignments'][0]['roleDefinitionId']='88888888-8888-4888-8888-888888888888';self.check('HOLD_UNRESOLVED_ROLE')
    def test_058_wildcard_reader_data_action(self):
        self.snapshot['role_definitions'][1]['dataActions']=['*'];self.check('HOLD_ROLE_DEFINITION')
    def test_059_reader_listkeys_action(self):
        self.snapshot['role_definitions'][1]['actions']=[LIST_KEYS];self.check('HOLD_CREDENTIAL_ESCALATION')
    def test_060_reader_user_delegation_action(self):
        self.snapshot['role_definitions'][1]['actions']=[USER_DELEGATION];self.check('HOLD_CREDENTIAL_ESCALATION')
    def test_061_reader_not_data_actions(self):
        self.snapshot['role_definitions'][1]['notDataActions']=[TAG_WRITE];self.check('HOLD_ROLE_CONDITION')
    def test_062_role_no_data_action_array(self):
        self.snapshot['role_definitions'][0]['dataActions']=None;self.check('HOLD_ROLES')
    def test_063_role_type_broken(self):
        self.snapshot['role_definitions'][0]['roleType']='NotARole';self.check('HOLD_ROLES')
    def test_064_wrong_account_arm_id(self):
        with self.assertRaises(ValueError):dataclasses.replace(self.policy,account_id=ACCOUNT+'?sig=t')
    def test_065_wrong_quarantine_container(self):
        with self.assertRaises(ValueError):dataclasses.replace(self.policy,quarantine_id=Q.replace('quarantine','processed'))
    def test_066_same_actor_multiple_roles_disallowed(self):
        with self.assertRaises(ValueError):dataclasses.replace(self.policy,scanner_id=API)
    def test_067_management_group_missing(self):
        with self.assertRaises(ValueError):dataclasses.replace(self.policy,management_group_ids=())
    def test_068_nonboolean_setting(self):
        self.snapshot['storage_settings']['serviceSasBlocked']='true';self.check('HOLD_CREDENTIAL_SETTINGS')
    def test_069_hcl_nonstring_input(self):
        self.assertEqual(audit_quarantine_hcl(None)['state'],'HOLD_TERRAFORM_INPUT')
    def test_070_invalid_observation_cell(self):
        self.snapshot['observation']['etagAfter']=None;self.check('HOLD_OBSERVATION')
    def test_071_custom_no_tags_write_still_review(self):
        custom={'id':'77777777-7777-4777-8777-777777777777','roleType':'CustomRole','actions':[],
                'dataActions':[],'notActions':[],'notDataActions':[]}
        self.snapshot['role_definitions'].append(custom)
        self.snapshot['role_assignments'][1]['roleDefinitionId']=custom['id']
        self.check('HOLD_CUSTOM_ROLE')
    def test_072_custom_wildcard_write_not_safely_ignored(self):
        custom={'id':'77777777-7777-4777-8777-777777777777','roleType':'CustomRole','actions':[],
                'dataActions':['Microsoft.Storage/*'],'notActions':[],'notDataActions':[]}
        self.snapshot['role_definitions'].append(custom)
        self.snapshot['role_assignments'][3]['roleDefinitionId']=custom['id']
        self.check('HOLD_CUSTOM_ROLE')
    def test_073_extra_owner_at_subscription(self):
        sub='/subscriptions/'+SUB
        self.snapshot['role_assignments'].append(dict(self.snapshot['role_assignments'][0],scope=sub,principalId=API))
        self.check('HOLD_UNTRUSTED_TAG_WRITER')
    def test_074_extra_contributor_at_rg(self):
        rg='/subscriptions/'+SUB+'/resourceGroups/rg1'
        self.snapshot['role_assignments'].append(dict(self.snapshot['role_assignments'][3],scope=rg,roleDefinitionId=CONTRIBUTOR))
        self.check('HOLD_QUARANTINE_CONTENT_WRITER')
    def test_075_empty_snapshot_audit_never_releases(self):
        self.snapshot={};self.assertFalse(self.check('HOLD_SNAPSHOT')['document_release_authorized'])
    def test_076_detect_hcl_comment_only_not_a_grant(self):
        self.assertEqual(audit_quarantine_hcl('# api_blob_contributor Storage Blob Data Contributor')['state'],'HOLD_TERRAFORM_UNRECOGNIZED')

if __name__=='__main__':unittest.main()
