"""T135 deterministic negative coverage for Azure Event Grid -> Service Bus IAM.

Every fixture is synthetic. The output is untrusted even for a clean route.
"""
import copy
import dataclasses
import unittest

from boai.event_route_audit import RoutePolicy, BUILTINS, audit_delivery_route

SUB = '11111111-1111-4111-8111-111111111111'
PUB = '22222222-2222-4222-8222-222222222222'
DEL = '33333333-3333-4333-8333-333333333333'
RCV = '44444444-4444-4444-8444-444444444444'
TOPIC = f'/subscriptions/{SUB}/resourceGroups/rg1/providers/Microsoft.EventGrid/topics/scan-results'
QUEUE = f'/subscriptions/{SUB}/resourceGroups/rg1/providers/Microsoft.ServiceBus/namespaces/ns1/queues/scan-results'
NAMESPACE = QUEUE.rsplit('/queues/',1)[0]
RESOURCE_GROUP = f'/subscriptions/{SUB}/resourceGroups/rg1'
SUBSCRIPTION = f'/subscriptions/{SUB}'
MG = '/providers/Microsoft.Management/managementGroups/mg-root-synthetic'


def baseline():
    policy = RoutePolicy(subscription_id=SUB,topic_id=TOPIC,scan_results_queue_id=QUEUE,
        defender_publisher_object_id=PUB,topic_delivery_identity_object_id=DEL,
        worker_receiver_identity_object_id=RCV, management_group_scopes=(MG,))
    scopes = [{'scope': scope, 'complete': True} for scope in policy.ancestor_scopes]
    identities = {
        'publisher': {'objectId':PUB,'principalType':'ServicePrincipal','bindingKind':'DEFENDER_SERVICE_PRINCIPAL'},
        'delivery': {'objectId':DEL,'principalType':'ServicePrincipal','bindingKind':'EVENTGRID_TOPIC_SYSTEM_ASSIGNED'},
        'receiver': {'objectId':RCV,'principalType':'ServicePrincipal','bindingKind':'WORKER_USER_ASSIGNED'},
    }
    role_definitions = []
    for item in BUILTINS.values():
        role_definitions.append({'id':item['id'],'roleName':item['name'],
            'roleType':'BuiltInRole', 'permissions':{
                'actions':list(item['actions']), 'notActions':[],
                'dataActions':list(item['dataActions']), 'notDataActions':[],
            }})
    def grant(scope, actor, kind):
        return {'scope':scope,'principalId':actor,'roleDefinitionId':BUILTINS[kind]['id'],
                'condition':None,'conditionVersion':None,'delegatedManagedIdentityResourceId':None}
    grants = [grant(TOPIC,PUB,'publisher'),grant(QUEUE,DEL,'delivery'),grant(QUEUE,RCV,'receiver')]
    settings = {
        'topicId':TOPIC,'queueId':QUEUE,'topicSystemAssignedIdentity':True,
        'eventSubscriptionDeliveryIdentity':'SystemAssigned', 'topicLocalAuthEnabled':False,
        'serviceBusLocalAuthEnabled':False,'defenderEnabled':True,
        'topicPublicNetworkAccessEnabled':True,'publicTopicExceptionApproved':True,
        'destinationType':'ServiceBusQueue',
    }
    snapshot = {
        'mode':'OFFLINE_SYNTHETIC','export_complete':True,
        'scope_coverage':scopes,'principals':identities,'role_definitions':role_definitions,
        'role_assignments':grants,'route_settings':settings,
        'group_memberships':[],'deny_assignments':[],
        'eligible_assignments':[],'delegated_assignments':[],
    }
    return policy, snapshot


class EventRouteAuditTests(unittest.TestCase):
    def setUp(self):
        self.policy, self.snapshot = baseline()

    def verdict(self, expected):
        r=audit_delivery_route(self.policy,self.snapshot)
        self.assertEqual(r['state'],expected,r)
        for key in ('publisher_attested','defender_verified_clean','document_release_authorized','azure_environment_verified'):
            self.assertIs(r[key],False)
        self.assertEqual(r['document_state'],'PENDING_SCAN')
        return r

    def test_001_clean_snapshot_stays_unattested(self):
        self.verdict('STATIC_ROUTE_CONSISTENT_UNATTESTED')
    def test_002_good_snapshot_cannot_release_document(self):
        self.assertFalse(self.verdict('STATIC_ROUTE_CONSISTENT_UNATTESTED')['document_release_authorized'])
    def test_003_good_snapshot_is_not_azure_attestation(self):
        self.assertFalse(self.verdict('STATIC_ROUTE_CONSISTENT_UNATTESTED')['azure_environment_verified'])
    def test_004_ancestor_scope_enumeration(self):
        self.assertEqual(set(s.lower() for s in self.policy.ancestor_scopes),
                         set(s.lower() for s in (MG,SUBSCRIPTION,RESOURCE_GROUP,TOPIC,NAMESPACE,QUEUE)))
    def test_005_principal_separation(self):
        self.assertEqual(len({PUB,DEL,RCV}),3)
    def test_006_missing_policy(self):
        self.policy=None;self.verdict('HOLD_ROUTE_POLICY')
    def test_007_missing_snapshot(self):
        self.snapshot=None;self.verdict('HOLD_SNAPSHOT_SCHEMA')
    def test_008_unknown_envelope_key(self):
        self.snapshot['unreviewed']=True;self.verdict('HOLD_SNAPSHOT_SCHEMA')
    def test_009_missing_envelope_key(self):
        del self.snapshot['role_assignments'];self.verdict('HOLD_SNAPSHOT_SCHEMA')
    def test_010_wrong_mode(self):
        self.snapshot['mode']='LIVE_VERIFIED';self.verdict('HOLD_SNAPSHOT_PROVENANCE')
    def test_011_missing_export_complete_assertion(self):
        self.snapshot['export_complete']=None;self.verdict('HOLD_SNAPSHOT_PROVENANCE')
    def test_012_false_export_complete_assertion(self):
        self.snapshot['export_complete']=False;self.verdict('HOLD_SNAPSHOT_PROVENANCE')
    def test_013_group_expansion_unknown(self):
        self.snapshot['group_memberships']=[{'id':'unresolved'}];self.verdict('HOLD_UNRESOLVED_IDENTITY')
    def test_014_deny_assignment_unknown(self):
        self.snapshot['deny_assignments']=[{'id':'unresolved'}];self.verdict('HOLD_UNRESOLVED_IDENTITY')
    def test_015_pim_eligible_assignment_unknown(self):
        self.snapshot['eligible_assignments']=[{'id':'unresolved'}];self.verdict('HOLD_UNRESOLVED_IDENTITY')
    def test_016_delegated_assignment_unknown(self):
        self.snapshot['delegated_assignments']=[{'id':'unresolved'}];self.verdict('HOLD_UNRESOLVED_IDENTITY')
    def test_017_missing_subscription_coverage(self):
        self.snapshot['scope_coverage']=[x for x in self.snapshot['scope_coverage'] if x['scope'].lower()!=SUBSCRIPTION.lower()]
        self.verdict('HOLD_SCOPE_COVERAGE')
    def test_018_missing_resource_group_coverage(self):
        self.snapshot['scope_coverage']=[x for x in self.snapshot['scope_coverage'] if x['scope'].lower()!=RESOURCE_GROUP.lower()]
        self.verdict('HOLD_SCOPE_COVERAGE')
    def test_019_missing_namespace_coverage(self):
        self.snapshot['scope_coverage']=[x for x in self.snapshot['scope_coverage'] if x['scope'].lower()!=NAMESPACE.lower()]
        self.verdict('HOLD_SCOPE_COVERAGE')
    def test_020_missing_topic_coverage(self):
        self.snapshot['scope_coverage']=[x for x in self.snapshot['scope_coverage'] if x['scope'].lower()!=TOPIC.lower()]
        self.verdict('HOLD_SCOPE_COVERAGE')
    def test_021_missing_queue_coverage(self):
        self.snapshot['scope_coverage']=[x for x in self.snapshot['scope_coverage'] if x['scope'].lower()!=QUEUE.lower()]
        self.verdict('HOLD_SCOPE_COVERAGE')
    def test_022_ancestor_coverage_incomplete(self):
        self.snapshot['scope_coverage'][0]['complete']=False;self.verdict('HOLD_SCOPE_COVERAGE')
    def test_023_duplicate_coverage(self):
        self.snapshot['scope_coverage'][0]['scope']=self.snapshot['scope_coverage'][1]['scope']
        self.verdict('HOLD_SCOPE_COVERAGE')
    def test_024_wrong_coverage_scope(self):
        self.snapshot['scope_coverage'][0]['scope']='/subscriptions/99999999-9999-4999-8999-999999999999'
        self.verdict('HOLD_SCOPE_COVERAGE')
    def test_025_coverage_claim_as_string(self):
        self.snapshot['scope_coverage']='complete';self.verdict('HOLD_SCOPE_COVERAGE')
    def test_026_wrong_publisher_id(self):
        self.snapshot['principals']['publisher']['objectId']=DEL;self.verdict('HOLD_IDENTITY_BINDING')
    def test_027_wrong_delivery_id(self):
        self.snapshot['principals']['delivery']['objectId']=PUB;self.verdict('HOLD_IDENTITY_BINDING')
    def test_028_wrong_receiver_id(self):
        self.snapshot['principals']['receiver']['objectId']=DEL;self.verdict('HOLD_IDENTITY_BINDING')
    def test_029_user_principal_instead_of_service_principal(self):
        self.snapshot['principals']['publisher']['principalType']='User';self.verdict('HOLD_IDENTITY_BINDING')
    def test_030_wrong_delivery_identity_kind(self):
        self.snapshot['principals']['delivery']['bindingKind']='USER_ASSIGNED';self.verdict('HOLD_IDENTITY_BINDING')
    def test_031_missing_receiver_identity(self):
        del self.snapshot['principals']['receiver'];self.verdict('HOLD_IDENTITY_BINDING')
    def test_032_topic_local_keys_enabled(self):
        self.snapshot['route_settings']['topicLocalAuthEnabled']=True;self.verdict('HOLD_ROUTE_CONFIGURATION')
    def test_033_service_bus_local_keys_enabled(self):
        self.snapshot['route_settings']['serviceBusLocalAuthEnabled']=True;self.verdict('HOLD_ROUTE_CONFIGURATION')
    def test_034_public_exception_unapproved(self):
        self.snapshot['route_settings']['publicTopicExceptionApproved']=False;self.verdict('HOLD_ROUTE_CONFIGURATION')
    def test_035_topic_not_public_but_claims_route(self):
        self.snapshot['route_settings']['topicPublicNetworkAccessEnabled']=False;self.verdict('HOLD_ROUTE_CONFIGURATION')
    def test_036_defender_disabled(self):
        self.snapshot['route_settings']['defenderEnabled']=False;self.verdict('HOLD_ROUTE_CONFIGURATION')
    def test_037_delivery_identity_none(self):
        self.snapshot['route_settings']['eventSubscriptionDeliveryIdentity']='None';self.verdict('HOLD_ROUTE_CONFIGURATION')
    def test_038_topic_identity_missing(self):
        self.snapshot['route_settings']['topicSystemAssignedIdentity']=False;self.verdict('HOLD_ROUTE_CONFIGURATION')
    def test_039_queue_destination_replaced(self):
        self.snapshot['route_settings']['queueId']=TOPIC;self.verdict('HOLD_ROUTE_CONFIGURATION')
    def test_040_topic_endpoint_replaced(self):
        self.snapshot['route_settings']['topicId']=QUEUE;self.verdict('HOLD_ROUTE_CONFIGURATION')
    def test_041_webhook_destination_wrong(self):
        self.snapshot['route_settings']['destinationType']='Webhook';self.verdict('HOLD_ROUTE_CONFIGURATION')
    def test_042_missing_settings(self):
        del self.snapshot['route_settings']['defenderEnabled'];self.verdict('HOLD_ROUTE_CONFIGURATION')
    def test_043_built_in_role_id_replaced(self):
        self.snapshot['role_definitions'][0]['id']=BUILTINS['receiver']['id'];self.verdict('HOLD_ROLE_DEFINITIONS')
    def test_044_custom_role_injected(self):
        self.snapshot['role_definitions'][0]['roleType']='CustomRole';self.verdict('HOLD_ROLE_DEFINITIONS')
    def test_045_renamed_role(self):
        self.snapshot['role_definitions'][0]['roleName']='Owner';self.verdict('HOLD_ROLE_DEFINITIONS')
    def test_046_extra_data_action(self):
        self.snapshot['role_definitions'][1]['permissions']['dataActions'].append('Microsoft.ServiceBus/*')
        self.verdict('HOLD_ROLE_DEFINITIONS')
    def test_047_action_wildcard_instead_of_pinned_definition(self):
        self.snapshot['role_definitions'][2]['permissions']['actions']=['*']
        self.verdict('HOLD_ROLE_DEFINITIONS')
    def test_048_notactions_injected(self):
        self.snapshot['role_definitions'][1]['permissions']['notActions']=['*']
        self.verdict('HOLD_ROLE_DEFINITIONS')
    def test_049_notdataactions_injected(self):
        self.snapshot['role_definitions'][0]['permissions']['notDataActions']=['*']
        self.verdict('HOLD_ROLE_DEFINITIONS')
    def test_050_missing_role_definition(self):
        self.snapshot['role_definitions'].pop();self.verdict('HOLD_ROLE_DEFINITIONS')
    def test_051_missing_publisher_grant(self):
        self.snapshot['role_assignments'].pop(0);self.verdict('HOLD_ROLE_ASSIGNMENTS')
    def test_052_missing_delivery_grant(self):
        self.snapshot['role_assignments'].pop(1);self.verdict('HOLD_ROLE_ASSIGNMENTS')
    def test_053_missing_receiver_grant(self):
        self.snapshot['role_assignments'].pop();self.verdict('HOLD_ROLE_ASSIGNMENTS')
    def test_054_extra_publisher_other_principal(self):
        g=dict(self.snapshot['role_assignments'][0],principalId=RCV)
        self.snapshot['role_assignments'].append(g);self.verdict('HOLD_EXCESS_PERMISSION')
    def test_055_extra_receiver_at_topic_scope(self):
        g=dict(self.snapshot['role_assignments'][2],scope=TOPIC)
        self.snapshot['role_assignments'].append(g);self.verdict('HOLD_EXCESS_PERMISSION')
    def test_056_extra_sender_at_namespace_scope(self):
        g=dict(self.snapshot['role_assignments'][1],scope=NAMESPACE)
        self.snapshot['role_assignments'].append(g);self.verdict('HOLD_INHERITED_GRANT')
    def test_057_extra_sub_scope_owner(self):
        g=dict(self.snapshot['role_assignments'][0],scope=SUBSCRIPTION,roleDefinitionId='00000000-0000-4000-8000-000000000000')
        self.snapshot['role_assignments'].append(g);self.verdict('HOLD_INHERITED_GRANT')
    def test_058_extra_rg_scope_grant(self):
        g=dict(self.snapshot['role_assignments'][0],scope=RESOURCE_GROUP)
        self.snapshot['role_assignments'].append(g);self.verdict('HOLD_INHERITED_GRANT')
    def test_059_duplicate_grant(self):
        self.snapshot['role_assignments'].append(dict(self.snapshot['role_assignments'][0]))
        self.verdict('HOLD_DUPLICATE_ASSIGNMENT')
    def test_060_conditional_assignment(self):
        self.snapshot['role_assignments'][0]['condition']="true";self.verdict('HOLD_ROLE_CONDITION')
    def test_061_condition_version_untrusted(self):
        self.snapshot['role_assignments'][0]['conditionVersion']='2.0';self.verdict('HOLD_ROLE_CONDITION')
    def test_062_delegated_identity_untrusted(self):
        self.snapshot['role_assignments'][0]['delegatedManagedIdentityResourceId']=TOPIC
        self.verdict('HOLD_ROLE_CONDITION')
    def test_063_custom_role_assigned(self):
        self.snapshot['role_assignments'][0]['roleDefinitionId']='00000000-0000-4000-8000-000000000000'
        self.verdict('HOLD_EXCESS_PERMISSION')
    def test_064_publisher_and_receiver_swapped(self):
        self.snapshot['role_assignments'][0]['principalId']=RCV;self.verdict('HOLD_EXCESS_PERMISSION')
    def test_065_delivery_identity_not_sender(self):
        self.snapshot['role_assignments'][1]['roleDefinitionId']=BUILTINS['receiver']['id']
        self.verdict('HOLD_EXCESS_PERMISSION')
    def test_066_worker_identity_gains_sender(self):
        self.snapshot['role_assignments'][2]['roleDefinitionId']=BUILTINS['delivery']['id']
        self.verdict('HOLD_EXCESS_PERMISSION')
    def test_067_external_scope_grant(self):
        self.snapshot['role_assignments'][0]['scope']='/subscriptions/77777777-7777-4777-8777-777777777777'
        self.verdict('HOLD_SCOPE_COVERAGE')
    def test_068_assignment_unknown_field(self):
        self.snapshot['role_assignments'][0]['trustedBy']='caller';self.verdict('HOLD_ROLE_ASSIGNMENTS')
    def test_069_wrong_assignment_type(self):
        self.snapshot['role_assignments'][0]['scope']=None;self.verdict('HOLD_ROLE_ASSIGNMENTS')
    def test_070_unbounded_role_assignments(self):
        self.snapshot['role_assignments'] *= 44;self.verdict('HOLD_ROLE_ASSIGNMENTS')
    def test_071_invalid_guid_policy(self):
        with self.assertRaises(ValueError):dataclasses.replace(self.policy,subscription_id='garbage')
    def test_072_duplicated_principal_policy(self):
        with self.assertRaises(ValueError):dataclasses.replace(self.policy,worker_receiver_identity_object_id=PUB)
    def test_073_cross_subscription_topic_rejected(self):
        with self.assertRaises(ValueError):dataclasses.replace(self.policy,topic_id=TOPIC.replace(SUB,'88888888-8888-4888-8888-888888888888'))
    def test_074_topic_path_query_rejected(self):
        with self.assertRaises(ValueError):dataclasses.replace(self.policy,topic_id=TOPIC+'?sig=forgery')
    def test_075_wrong_queue_name_rejected(self):
        with self.assertRaises(ValueError):dataclasses.replace(self.policy,scan_results_queue_id=QUEUE.replace('/scan-results','/document-jobs'))
    def test_076_queue_path_segment_prefix_rejected(self):
        with self.assertRaises(ValueError):dataclasses.replace(self.policy,scan_results_queue_id=QUEUE+'/other')
    def test_077_case_insensitive_azure_resource_id_policy(self):
        self.snapshot['route_settings']['topicId']=TOPIC.lower()
        self.snapshot['route_settings']['queueId']=QUEUE.lower()
        self.verdict('STATIC_ROUTE_CONSISTENT_UNATTESTED')
    def test_078_static_snapshot_does_not_grant_real_auth(self):
        self.assertEqual(self.verdict('STATIC_ROUTE_CONSISTENT_UNATTESTED')['evidence_scope'],'OFFLINE_SYNTHETIC_POLICY_SNAPSHOT')
    def test_079_missing_management_group_coverage(self):
        self.snapshot['scope_coverage']=[x for x in self.snapshot['scope_coverage'] if x['scope'].lower()!=MG.lower()]
        self.verdict('HOLD_SCOPE_COVERAGE')
    def test_080_management_group_inherited_publisher(self):
        g=dict(self.snapshot['role_assignments'][0],scope=MG)
        self.snapshot['role_assignments'].append(g)
        self.verdict('HOLD_INHERITED_GRANT')
    def test_081_management_group_hierarchy_unpinned(self):
        with self.assertRaises(ValueError):dataclasses.replace(self.policy,management_group_scopes=())


if __name__ == '__main__':
    unittest.main()
