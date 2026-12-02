"""T127 same-logical-partition transactional-outbox REST tests: all synthetic, no Azure."""
import copy
import hashlib
import json
import unittest
from boai import azure_rest as a


HASH = hashlib.sha256(b'synthetic-source-bytes').hexdigest()
DOC = {'id': 'doc0001', 'partitionKey': 'dept001', 'recordType': 'Document',
       'status': 'PENDING_SCAN', 'contentSha256': HASH, 'filename': 'test.txt'}
OUT = {'id': 'event0001', 'partitionKey': 'dept001', 'recordType': 'Outbox',
       'status': 'PENDING_DISPATCH', 'eventType': 'SCAN_REQUESTED',
       'documentId': 'doc0001', 'contentSha256': HASH}


class FakeIdentity:
    def __init__(self): self.audiences = []
    def token(self, service):
        self.audiences.append(service)
        return 'test-token-no-network'


class FakeTransport:
    def __init__(self):
        self.calls = []
        self.response = a.Response(200, {}, b'[{"statusCode":201},{"statusCode":201}]')
        self.responses = None
    def __call__(self, method, url, headers, body):
        self.calls.append((method, url, headers, body))
        if self.responses is not None:
            next_result = self.responses.pop(0)
            if isinstance(next_result, Exception):
                raise next_result
            return next_result
        return self.response


class AtomicBatchTests(unittest.TestCase):
    def setUp(self):
        self.fake = FakeTransport()
        self.identity = FakeIdentity()
        self.cosmos = a.CosmosRest(a.AzureRest(self.identity, self.fake), 'dbaccount1', 'backoffice', 'records')

    def send(self, document=None, outbox=None, partition_key='dept001'):
        return self.cosmos.atomic_document_outbox(partition_key=partition_key,
                  document=copy.deepcopy(DOC if document is None else document),
                  outbox=copy.deepcopy(OUT if outbox is None else outbox))

    def expect(self, reason, action):
        with self.assertRaises(a.ProtocolBlocked) as cx:
            action()
        self.assertEqual(str(cx.exception), reason)

    def test_01_exactly_one_batch_post_and_two_create_ops(self):
        result = self.send()
        self.assertEqual(len(self.fake.calls), 1)
        method, url, headers, body = self.fake.calls[0]
        self.assertEqual(method, 'POST')
        self.assertEqual(url, 'https://dbaccount1.documents.azure.com/dbs/backoffice/colls/records/docs')
        self.assertEqual(json.loads(body), [{'operationType':'Create', 'resourceBody': DOC},
                                            {'operationType':'Create', 'resourceBody': OUT}])
        self.assertEqual(result['state'], 'COMMITTED_CONFIRMED_OFFLINE_PROTOCOL')
        self.assertEqual(result['outbox_id'], OUT['id'])
        self.assertEqual(result['content_sha256'], HASH)

    def test_02_cosmos_atomic_headers(self):
        self.send()
        headers = self.fake.calls[0][2]
        self.assertEqual(headers['x-ms-cosmos-is-batch-request'], 'True')
        self.assertEqual(headers['x-ms-cosmos-batch-atomic'], 'True')
        self.assertEqual(headers['x-ms-documentdb-partitionkey'], '["dept001"]')
        self.assertEqual(headers['x-ms-version'], '2018-12-31')
        self.assertEqual(headers['Content-Type'], 'application/json')
        self.assertEqual(headers['Accept'], 'application/json')
        self.assertTrue(headers['Authorization'].startswith('type%3Daad%26ver%3D1.0'))
        self.assertEqual(self.identity.audiences, ['cosmos'])

    def test_03_207_multi_status_rejected(self):
        self.fake.response = a.Response(207, {}, b'[{"statusCode":201},{"statusCode":424}]')
        self.expect('COSMOS_BATCH_NOT_CONFIRMED', self.send)

    def test_04_http_409_does_not_silently_retry_or_write_separately(self):
        self.fake.response = a.Response(409, {}, b'conflict')
        self.expect('REMOTE_HTTP_REJECTED', self.send)
        self.assertEqual(len(self.fake.calls), 1)

    def test_05_http_429_does_not_blind_retry(self):
        self.fake.response = a.Response(429, {}, b'too many')
        self.expect('REMOTE_HTTP_REJECTED', self.send)
        self.assertEqual(len(self.fake.calls), 1)

    def test_06_http_200_with_embedded_conflict_is_not_success(self):
        self.fake.response = a.Response(200, {}, b'[{"statusCode":409},{"statusCode":424}]')
        self.expect('COSMOS_BATCH_NOT_CONFIRMED', self.send)

    def test_07_http_200_with_wrong_operation_count_fails(self):
        self.fake.response = a.Response(200, {}, b'[{"statusCode":201}]')
        self.expect('COSMOS_BATCH_NOT_CONFIRMED', self.send)

    def test_08_http_200_with_empty_response_fails(self):
        self.fake.response = a.Response(200, {}, b'')
        self.expect('MALFORMED_RESPONSE_JSON', self.send)

    def test_09_duplicate_json_status_keys_rejected(self):
        self.fake.response = a.Response(200, {}, b'[{"statusCode":201,"statusCode":409},{"statusCode":201}]')
        self.expect('MALFORMED_RESPONSE_JSON', self.send)

    def test_10_string_status_codes_rejected(self):
        self.fake.response = a.Response(200, {}, b'[{"statusCode":"201"},{"statusCode":201}]')
        self.expect('COSMOS_BATCH_NOT_CONFIRMED', self.send)

    def test_11_bool_status_codes_rejected(self):
        self.fake.response = a.Response(200, {}, b'[{"statusCode":true},{"statusCode":201}]')
        self.expect('COSMOS_BATCH_NOT_CONFIRMED', self.send)

    def test_12_wrong_partition_rejected_before_network(self):
        out = dict(OUT, partitionKey='dept002')
        self.expect('PARTITION_KEY_MISMATCH', lambda: self.send(outbox=out))
        self.assertEqual(self.fake.calls, [])
        self.assertEqual(self.identity.audiences, [])

    def test_13_invalid_partition_identifier_rejected(self):
        self.expect('COSMOS_BATCH_INPUT_INVALID', lambda: self.send(partition_key='../dept'))

    def test_14_duplicate_ids_rejected_before_network(self):
        self.expect('COSMOS_OUTBOX_REFERENCE_INVALID', lambda: self.send(outbox=dict(OUT,id='doc0001')))

    def test_15_outbox_wrong_document_id_rejected(self):
        self.expect('COSMOS_OUTBOX_REFERENCE_INVALID', lambda: self.send(outbox=dict(OUT,documentId='doc9999')))

    def test_16_wrong_content_sha_rejected(self):
        self.expect('COSMOS_CONTENT_BINDING_INVALID', lambda: self.send(outbox=dict(OUT,contentSha256='a'*64)))

    def test_17_uppercase_sha_rejected(self):
        self.expect('COSMOS_CONTENT_BINDING_INVALID', lambda: self.send(document=dict(DOC,contentSha256=HASH.upper())))

    def test_18_invalid_record_types_rejected(self):
        self.expect('COSMOS_BATCH_RECORD_TYPE_INVALID', lambda: self.send(outbox=dict(OUT,recordType='Document')))

    def test_19_successful_scan_status_not_allowed_at_intake(self):
        self.expect('COSMOS_BATCH_UNSAFE_INITIAL_STATE', lambda: self.send(document=dict(DOC,status='SCAN_APPROVED')))

    def test_20_dispatched_event_not_allowed_at_intake(self):
        self.expect('COSMOS_BATCH_UNSAFE_INITIAL_STATE', lambda: self.send(outbox=dict(OUT,status='DISPATCHED')))

    def test_21_wrong_event_type_rejected(self):
        self.expect('COSMOS_BATCH_UNSAFE_INITIAL_STATE', lambda: self.send(outbox=dict(OUT,eventType='AI_SUMMARIZED')))

    def test_22_no_nonfinite_json(self):
        self.expect('COSMOS_BATCH_INPUT_INVALID', lambda: self.send(document=[]))

    def test_23_oversized_batch_rejected_before_network(self):
        self.expect('PAYLOAD_TOO_LARGE', lambda: self.send(document=dict(DOC,note='x'*128000)))
        self.assertEqual(len(self.fake.calls), 0)

    def test_24_unknown_outcome_is_not_assumed_success(self):
        self.fake.responses = [a.ProtocolBlocked('NETWORK_UNAVAILABLE')]
        self.expect('NETWORK_UNAVAILABLE', self.send)
        self.assertEqual(len(self.fake.calls), 1)

    def test_25_reconciliation_reads_fixed_ids_once_each(self):
        self.fake.responses = [a.Response(200, {}, json.dumps(DOC).encode()),
                               a.Response(200, {}, json.dumps(OUT).encode())]
        result = self.cosmos.confirm_document_outbox(partition_key='dept001',document=DOC,outbox=OUT)
        self.assertEqual(result['state'],'BOTH_RECORDS_PRESENT_OFFLINE_PROTOCOL')
        self.assertEqual(len(self.fake.calls),2)
        self.assertTrue(all(c[0]=='GET' for c in self.fake.calls))
        self.assertTrue(self.fake.calls[0][1].endswith('/docs/doc0001'))
        self.assertTrue(self.fake.calls[1][1].endswith('/docs/event0001'))

    def test_26_reconciliation_missing_document_fails_closed(self):
        self.fake.responses=[a.Response(404,{},b'')]
        self.expect('REMOTE_HTTP_REJECTED',lambda:self.cosmos.confirm_document_outbox(partition_key='dept001',document=DOC,outbox=OUT))
        self.assertEqual(len(self.fake.calls),1)

    def test_27_reconciliation_missing_outbox_fails_closed(self):
        self.fake.responses=[a.Response(200,{},json.dumps(DOC).encode()),a.Response(404,{},b'')]
        self.expect('REMOTE_HTTP_REJECTED',lambda:self.cosmos.confirm_document_outbox(partition_key='dept001',document=DOC,outbox=OUT))

    def test_28_reconciliation_changed_content_hash_fails(self):
        bad=dict(OUT,contentSha256='f'*64)
        self.fake.responses=[a.Response(200,{},json.dumps(DOC).encode()),a.Response(200,{},json.dumps(bad).encode())]
        self.expect('COSMOS_RECONCILIATION_MISMATCH',lambda:self.cosmos.confirm_document_outbox(partition_key='dept001',document=DOC,outbox=OUT))

    def test_29_reconciliation_wrong_outbox_parent_fails(self):
        bad=dict(OUT,documentId='doc0002')
        self.fake.responses=[a.Response(200,{},json.dumps(DOC).encode()),a.Response(200,{},json.dumps(bad).encode())]
        self.expect('COSMOS_RECONCILIATION_MISMATCH',lambda:self.cosmos.confirm_document_outbox(partition_key='dept001',document=DOC,outbox=OUT))

    def test_30_reconciliation_wrong_partition_fails(self):
        bad=dict(OUT,partitionKey='dept999')
        self.fake.responses=[a.Response(200,{},json.dumps(DOC).encode()),a.Response(200,{},json.dumps(bad).encode())]
        self.expect('COSMOS_RECONCILIATION_MISMATCH',lambda:self.cosmos.confirm_document_outbox(partition_key='dept001',document=DOC,outbox=OUT))

    def test_31_reconciliation_unknown_state_fails(self):
        bad=dict(OUT,status='WHATEVER')
        self.fake.responses=[a.Response(200,{},json.dumps(DOC).encode()),a.Response(200,{},json.dumps(bad).encode())]
        self.expect('COSMOS_RECONCILIATION_STATE_INVALID',lambda:self.cosmos.confirm_document_outbox(partition_key='dept001',document=DOC,outbox=OUT))

    def test_32_reconciliation_scan_progress_is_not_scan_proof(self):
        d=dict(DOC,status='SCAN_APPROVED')
        o=dict(OUT,status='DISPATCHED')
        self.fake.responses=[a.Response(200,{},json.dumps(d).encode()),a.Response(200,{},json.dumps(o).encode())]
        r=self.cosmos.confirm_document_outbox(partition_key='dept001',document=DOC,outbox=OUT)
        self.assertIn('OFFLINE_PROTOCOL',r['state'])
        self.assertNotIn('CLEAN',r['state'])

    def test_33_reconciliation_invalid_json_rejected(self):
        self.fake.responses=[a.Response(200,{},b'{"id":}')]
        self.expect('MALFORMED_RESPONSE_JSON',lambda:self.cosmos.confirm_document_outbox(partition_key='dept001',document=DOC,outbox=OUT))

    def test_34_no_network_on_invalid_input_reconcile(self):
        self.expect('COSMOS_OUTBOX_REFERENCE_INVALID',lambda:self.cosmos.confirm_document_outbox(partition_key='dept001',document=DOC,outbox=dict(OUT,documentId='bad')))
        self.assertEqual(self.fake.calls,[])

    def test_35_release_fails_closed(self):
        self.assertEqual(a.azure_readiness()['cosmos_atomic_document_outbox'],'OFFLINE_PROTOCOL_ONLY_NOT_CONNECTED')
        self.assertEqual(a.azure_readiness()['azure_live_calls'],'NOT_EXECUTED')
        self.assertEqual(a.azure_readiness()['release'],'NO_GO')

if __name__=='__main__':
    unittest.main()
