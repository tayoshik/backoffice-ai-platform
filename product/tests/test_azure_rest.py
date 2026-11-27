"""T116 no-network tests. No credentials or live Azure endpoints used."""
import json
import time
import unittest
from urllib.parse import parse_qs, unquote, urlsplit
from boai import azure_rest as a

class Recorder:
    def __init__(self,response=None):
        self.calls=[]
        self.response=response or a.Response(201, {'ETag':'"v1"'},b'{}')
    def __call__(self,method,url,headers,body):
        self.calls.append((method,url,headers,body))
        return self.response

class TokenStub:
    def __init__(self): self.calls=[]
    def token(self,resource):
        self.calls.append(resource)
        return 'opaque-test-token'

class AzureRestContracts(unittest.TestCase):
    def setUp(self):
        self.tokens=TokenStub()
        self.rec=Recorder()
        self.rest=a.AzureRest(self.tokens,self.rec)
    def blocked(self,reason,fn):
        with self.assertRaises(a.ProtocolBlocked) as cm: fn()
        self.assertEqual(str(cm.exception),reason)
    def test_01_blob_put_is_https_immutable_quarantine(self):
        r=a.BlobRest(self.rest,'storage001','quarantine').put_quarantine('doc001',b'hello')
        method,url,h,body=self.rec.calls[-1]
        self.assertEqual(method,'PUT');self.assertEqual(body,b'hello')
        self.assertEqual(url,'https://storage001.blob.core.windows.net/quarantine/doc001')
        self.assertEqual(h['If-None-Match'],'*');self.assertEqual(h['Authorization'],'Bearer opaque-test-token')
        self.assertEqual(h['x-ms-blob-type'],'BlockBlob')
    def test_02_empty_blob_rejected(self):
        self.blocked('INVALID_BLOB_SIZE',lambda: a.BlobRest(self.rest,'storage001','quarantine').put_quarantine('doc001',b''))
    def test_03_unsafe_blob_id_rejected(self):
        self.blocked('INVALID_RESOURCE_IDENTIFIER',lambda: a.BlobRest(self.rest,'storage001','quarantine').put_quarantine('../doc',b'x'))
    def test_04_wrong_cloud_host_rejected(self):
        self.blocked('UNAPPROVED_AZURE_HOST',lambda: self.rest.call('blob','evil.example.org','GET','/x'))
    def test_05_azure_cross_service_token_separation(self):
        self.rest.call('blob','storage001.blob.core.windows.net','GET','/x')
        self.rest.call('servicebus','queue01.servicebus.windows.net','GET','/x')
        self.assertEqual(self.tokens.calls,['blob','servicebus'])
    def test_06_no_bearer_override(self):
        self.blocked('AUTH_HEADER_OVERRIDE_DENIED',lambda: self.rest.call('blob','storage001.blob.core.windows.net','GET','/x',headers={'Authorization':'evil'}))
    def test_07_no_non_https_or_query_host(self):
        self.blocked('UNAPPROVED_AZURE_HOST',lambda: self.rest.call('search','evil.search.windows.net.evil.org','GET','/x'))
    def test_08_no_unsafe_path(self):
        self.blocked('UNSAFE_REST_PATH',lambda: self.rest.call('blob','storage001.blob.core.windows.net','GET','/../x'))
    def test_09_bounded_body_and_errors(self):
        self.blocked('PAYLOAD_TOO_LARGE',lambda: self.rest.call('blob','storage001.blob.core.windows.net','POST','/x',body=b'X'*128001))
        self.rec.response=a.Response(403, {}, b'SECRET')
        self.blocked('REMOTE_HTTP_REJECTED',lambda: self.rest.call('blob','storage001.blob.core.windows.net','GET','/x'))
    def test_10_cosmos_auth_url_encoded(self):
        c=a.CosmosRest(self.rest,'database1','backoffice','document-outbox')
        c.get_metadata(partition_key='dept001',doc_id='doc001')
        _,url,h,_=self.rec.calls[-1]
        self.assertEqual(unquote(h['Authorization']),'type=aad&ver=1.0&sig=opaque-test-token')
        self.assertEqual(h['x-ms-documentdb-partitionkey'],'["dept001"]')
        self.assertIn('/dbs/backoffice/colls/document-outbox/docs/doc001',url)
    def test_11_cosmos_partition_matches_tf(self):
        c=a.CosmosRest(self.rest,'database1','backoffice','document-outbox')
        c.create_metadata(partition_key='dept001',document={'id':'doc001','partitionKey':'dept001','status':'PENDING_SCAN'})
        _,_,h,b=self.rec.calls[-1]
        self.assertEqual(json.loads(b)['partitionKey'],'dept001')
        self.assertEqual(h['If-None-Match'],'*')
    def test_12_cosmos_wrong_partition_rejected(self):
        c=a.CosmosRest(self.rest,'database1','backoffice','document-outbox')
        self.blocked('PARTITION_KEY_MISMATCH',lambda:c.create_metadata(partition_key='dept001',document={'id':'doc001','partitionKey':'dept002'}))
    def test_13_cosmos_etag_required(self):
        c=a.CosmosRest(self.rest,'database1','backoffice','document-outbox')
        self.blocked('COSMOS_CAS_PRECONDITION_MISSING',lambda:c.replace_if_match(partition_key='dept001',document={'id':'doc001','partitionKey':'dept001'},etag='*'))
    def test_14_cosmos_cas_is_if_match(self):
        c=a.CosmosRest(self.rest,'database1','backoffice','document-outbox')
        c.replace_if_match(partition_key='dept001',document={'id':'doc001','partitionKey':'dept001'},etag='"v1"')
        self.assertEqual(self.rec.calls[-1][2]['If-Match'],'"v1"')
    def test_15_atomic_outbox_missing_inputs_fails_closed(self):
        c=a.CosmosRest(self.rest,'database1','backoffice','document-outbox')
        self.blocked('COSMOS_BATCH_INPUT_INVALID',c.atomic_document_outbox)
    def test_16_sb_send_idempotent_broker_id(self):
        sb=a.ServiceBusRest(self.rest,'jobsnamespace','document-jobs')
        sb.send('job001',{'id':'doc001'})
        method,url,h,b=self.rec.calls[-1]
        self.assertEqual(method,'POST');self.assertTrue(url.endswith('/document-jobs/messages'))
        self.assertEqual(json.loads(h['BrokerProperties'])['MessageId'],'job001')
    def test_17_sb_peeklock_sets_settlement(self):
        bp={'MessageId':'job001','LockToken':'abcd1234'}
        self.rec.response=a.Response(201,{'BrokerProperties':json.dumps(bp)},b'{"doc_id":"doc001"}')
        sb=a.ServiceBusRest(self.rest,'jobsnamespace','document-jobs')
        locked=sb.peek_lock()
        self.assertEqual(locked['payload'],{'doc_id':'doc001'})
        self.assertEqual(self.rec.calls[-1][1],'https://jobsnamespace.servicebus.windows.net/document-jobs/messages/head')
        sb.complete(locked)
        self.assertEqual(self.rec.calls[-1][0],'DELETE')
        self.assertTrue(self.rec.calls[-1][1].endswith('/document-jobs/messages/job001/abcd1234'))
    def test_18_missing_broker_lock_blocks(self):
        self.rec.response=a.Response(201,{},b'{}')
        self.blocked('BROKER_PROPERTIES_MISSING',lambda:a.ServiceBusRest(self.rest,'jobsnamespace','jobs').peek_lock())
    def test_19_settlement_without_lock_blocks(self):
        self.blocked('SETTLEMENT_LOCK_REQUIRED',lambda:a.ServiceBusRest(self.rest,'jobsnamespace','jobs').complete({}))
    def test_20_search_returns_ids_only(self):
        self.rec.response=a.Response(200,{},json.dumps({'value':[{'id':'doc001','content':'PRIVATE'}]}).encode())
        s=a.SearchRest(self.rest,'search0001','docs')
        self.assertEqual(s.query_candidate_ids('test','dept001'),['doc001'])
        method,url,h,b=self.rec.calls[-1]
        self.assertEqual(json.loads(b)['select'],'id')
        self.assertEqual(json.loads(b)['filter'],"departmentId eq 'dept001'")
        self.assertIn('api-version=2024-07-01',url)
    def test_21_search_does_not_authorize(self):
        self.assertIn('CANONICAL_COSMOS',a.azure_readiness()['search_acl'])
    def test_22_search_rejects_malformed_id(self):
        self.rec.response=a.Response(200,{},b'{"value":[{"id":"../d"}]}')
        self.blocked('INVALID_RESOURCE_IDENTIFIER',lambda:a.SearchRest(self.rest,'search001','docs').query_candidate_ids('x','dept001'))
    def test_23_user_approved_policy_recorded(self):
        p=a.APPROVED_LOCAL_POLICY
        self.assertTrue(p['owner_read']);self.assertTrue(p['same_department_manager_read']);self.assertFalse(p['cross_department_grants'])
        self.assertTrue(p['other_same_department_read_requires_manager_grant'])
        self.assertIn('NOT_FORMAL',p['status'])
    def test_24_no_release_upgrade(self):
        self.assertEqual(a.azure_readiness()['release'],'NO_GO')
        self.assertEqual(a.azure_readiness()['signed_st'],'0/20')

class IdentityTests(unittest.TestCase):
    def test_25_missing_runtime_broker_blocks(self):
        m=a.ManagedIdentity(endpoint='',header='',client_id='',now=lambda:1000)
        with self.assertRaisesRegex(a.ProtocolBlocked,'MANAGED_IDENTITY_NOT_CONFIGURED'):m.token('blob')
    def test_26_wrong_runtime_endpoint_blocks(self):
        m=a.ManagedIdentity(endpoint='http://evil.example.com/msi/token',header='x',now=lambda:1000)
        with self.assertRaisesRegex(a.ProtocolBlocked,'IDENTITY_ENDPOINT_NOT_LOCAL'):m.token('blob')
    def test_27_valid_local_broker_and_cache(self):
        calls=[]
        def fake(url,header):
            calls.append((url,header))
            return json.dumps({'access_token':'token-for-testing','expires_on':5000}).encode()
        m=a.ManagedIdentity(endpoint='http://127.0.0.1:42356/msi/token',header='synthetic-only',now=lambda:1000,fetch=fake)
        self.assertEqual(m.token('blob'),'token-for-testing');self.assertEqual(m.token('blob'),'token-for-testing')
        self.assertEqual(len(calls),1)
        self.assertEqual(parse_qs(urlsplit(calls[0][0]).query)['resource'],['https://storage.azure.com/'])
        self.assertEqual(calls[0][1],{'X-IDENTITY-HEADER':'synthetic-only'})
    def test_28_independent_token_audiences(self):
        seen=[]
        def fake(url,h):
            seen.append(parse_qs(urlsplit(url).query)['resource'][0]);return b'{"access_token":"local-test","expires_on":5000}'
        m=a.ManagedIdentity(endpoint='http://127.0.0.1:42356/msi/token',header='test',now=lambda:1000,fetch=fake)
        for service in ('blob','cosmos','servicebus','search'):m.token(service)
        self.assertEqual(len(set(seen)),4)
    def test_29_expiring_token_blocks(self):
        m=a.ManagedIdentity(endpoint='http://127.0.0.1:42356/msi/token',header='test',now=lambda:1000,
             fetch=lambda u,h:b'{"access_token":"local-test","expires_on":1090}')
        with self.assertRaisesRegex(a.ProtocolBlocked,'INVALID_MANAGED_IDENTITY_RESULT'):m.token('blob')
    def test_30_json_duplicate_token_blocks(self):
        m=a.ManagedIdentity(endpoint='http://127.0.0.1:42356/msi/token',header='test',now=lambda:1000,
             fetch=lambda u,h:b'{"access_token":"x","access_token":"y","expires_on":5000}')
        with self.assertRaisesRegex(a.ProtocolBlocked,'MALFORMED_RESPONSE_JSON'):m.token('blob')
    def test_31_identity_crlf_token_rejected(self):
        m=a.ManagedIdentity(endpoint='http://127.0.0.1:42356/msi/token',header='test',now=lambda:1000,
             fetch=lambda u,h:b'{"access_token":"t\\nok","expires_on":5000}')
        with self.assertRaisesRegex(a.ProtocolBlocked,'INVALID_MANAGED_IDENTITY_RESULT'):m.token('blob')
    def test_32_dont_bypass_unrecognized_resources(self):
        m=a.ManagedIdentity(endpoint='',header='')
        with self.assertRaisesRegex(a.ProtocolBlocked,'UNSUPPORTED_TOKEN_AUDIENCE'):m.token('rogue')
    def test_33_invalid_client_id_rejected(self):
        m=a.ManagedIdentity(endpoint='http://127.0.0.1:42356/msi/token',header='test',client_id='evil',now=lambda:1000)
        with self.assertRaisesRegex(a.ProtocolBlocked,'MANAGED_IDENTITY_CLIENT_ID_INVALID'):m.token('search')

    def test_34_identity_endpoint_query_override_denied(self):
        m=a.ManagedIdentity(endpoint='http://127.0.0.1:42356/msi/token?resource=evil',header='test',now=lambda:1000)
        with self.assertRaisesRegex(a.ProtocolBlocked,'IDENTITY_ENDPOINT_NOT_LOCAL'):m.token('blob')
    def test_35_identity_redirect_handler_never_follows(self):
        handler=a._NoRedirect()
        with self.assertRaisesRegex(a.ProtocolBlocked,'REDIRECT_NOT_ALLOWED'):
            handler.redirect_request(None,None,302,'Moved',{},'https://evil.example.com/token')

if __name__=='__main__':unittest.main()
