"""T134 zero-network Azure Monitor REST contract/attestation-boundary regressions."""
import copy
import dataclasses
import json
import unittest

from boai.monitor_log_adapter import (OfflineMonitorLogQuery, MonitorResponse,
    parse_monitor_response, MAX_RESPONSE, FIELDS, TOKEN_AUDIENCE, HOST, TIMESPAN)
from test_t133_origin_gate import baseline, NOW, WS


def make_envelope(row):
    cols = [{'name': c, 'type': 'datetime' if c in ('TimeGenerated', 'ScanFinishedTimeUtc') else 'string'} for c in FIELDS]
    return {'tables': [{'name': 'PrimaryResult', 'columns': cols,
                        'rows': [[row[c] for c in FIELDS]]}]}


class FakeTransport:
    def __init__(self, body):
        self.response = MonitorResponse(200, json.dumps(body).encode())
        self.calls = []
        self.error = None
    def __call__(self, method, url, headers, body):
        self.calls.append((method, url, headers, body))
        if self.error:
            raise self.error
        return self.response


class MonitorLogAdapterTests(unittest.TestCase):
    def setUp(self):
        self.binding, self.t132, self.row = baseline()
        self.transport = FakeTransport(make_envelope(self.row))
        self.audiences = []
        def token_provider(audience):
            self.audiences.append(audience)
            return 'offline-fixture-token'
        self.token_provider = token_provider
        self.adapter = OfflineMonitorLogQuery(workspace_id=WS, token_provider=token_provider,
                                              transport=self.transport)

    def check(self, expected, *, binding=None, t132=None):
        result = self.adapter.reconcile(self.binding if binding is None else binding,
                                        self.t132 if t132 is None else t132, now=NOW)
        self.assertEqual(result['state'], expected, result)
        self.assertFalse(result['publisher_attested'])
        self.assertFalse(result['defender_verified_clean'])
        self.assertFalse(result['document_release_authorized'])
        self.assertEqual(result['document_state'], 'PENDING_SCAN')
        return result

    def test_001_match_is_still_unattested(self):
        self.check('CORROBORATED_UNATTESTED')
    def test_002_post_only(self):
        self.check('CORROBORATED_UNATTESTED'); self.assertEqual(self.transport.calls[0][0], 'POST')
    def test_003_fixed_endpoint(self):
        self.check('CORROBORATED_UNATTESTED')
        self.assertEqual(self.transport.calls[0][1], f'{HOST}/v1/workspaces/{WS}/query')
    def test_004_no_querystring_or_redirect(self):
        self.check('CORROBORATED_UNATTESTED'); self.assertNotIn('?', self.transport.calls[0][1])
    def test_005_token_audience(self):
        self.check('CORROBORATED_UNATTESTED'); self.assertEqual(self.audiences, [TOKEN_AUDIENCE])
    def test_006_token_in_authorization_only(self):
        self.check('CORROBORATED_UNATTESTED')
        _,url,headers,body=self.transport.calls[0]
        self.assertEqual(headers['Authorization'], 'Bearer offline-fixture-token')
        self.assertNotIn(b'offline-fixture-token', body)
        self.assertNotIn('offline-fixture-token', url)
    def test_007_json_content_type(self):
        self.check('CORROBORATED_UNATTESTED')
        self.assertEqual(self.transport.calls[0][2]['Content-Type'], 'application/json')
    def test_008_one_fixed_workspace_no_crossworkspace(self):
        self.check('CORROBORATED_UNATTESTED')
        body=json.loads(self.transport.calls[0][3]);self.assertEqual(set(body), {'query','timespan'})
        self.assertNotIn('workspace(',body['query'])
    def test_009_query_restricts_account_and_correlation(self):
        self.check('CORROBORATED_UNATTESTED')
        query=json.loads(self.transport.calls[0][3])['query']
        self.assertIn('CorrelationId == "corr0001"',query)
        self.assertIn('StorageAccountName == "blobacct1"',query)
    def test_010_query_projects_only_audited_columns(self):
        self.check('CORROBORATED_UNATTESTED')
        query=json.loads(self.transport.calls[0][3])['query']
        self.assertIn('| project ' + ', '.join(FIELDS), query)
    def test_011_response_query_row_bound(self):
        self.check('CORROBORATED_UNATTESTED')
        self.assertIn('| take 9',json.loads(self.transport.calls[0][3])['query'])
    def test_012_timespan_is_bounded(self):
        self.check('CORROBORATED_UNATTESTED')
        self.assertEqual(json.loads(self.transport.calls[0][3])['timespan'], TIMESPAN)
    def test_013_mismatched_workspace_holds_before_token(self):
        other=dataclasses.replace(self.binding,workspace_id='33333333-3333-4333-8333-333333333333')
        self.check('HOLD_MONITOR_BINDING', binding=other)
        self.assertFalse(self.audiences)
    def test_014_untrusted_t132_holds_before_network(self):
        self.check('HOLD_MONITOR_T132',t132=dict(self.t132,state='HOLD_CONFLICT'))
        self.assertFalse(self.transport.calls)
    def test_015_t132_escalation_holds(self):
        self.check('HOLD_MONITOR_T132',t132=dict(self.t132,publisher_attested=True))
    def test_016_t132_release_escalation_holds(self):
        self.check('HOLD_MONITOR_T132',t132=dict(self.t132,document_release_authorized=True))
    def test_017_kql_injection_is_refused_before_token(self):
        attack=dataclasses.replace(self.binding,correlation_id='abc" | union Secrets |')
        self.check('HOLD_MONITOR_BINDING',binding=attack)
        self.assertFalse(self.transport.calls)
    def test_018_untrusted_token_provider_error_holds(self):
        def bad(_):raise RuntimeError('sensitive-token-error')
        adapter=OfflineMonitorLogQuery(workspace_id=WS,token_provider=bad,transport=self.transport)
        self.assertEqual(adapter.reconcile(self.binding,self.t132,now=NOW)['state'],'HOLD_MONITOR_TOKEN')
    def test_019_blank_token_holds(self):
        self.adapter=OfflineMonitorLogQuery(workspace_id=WS,token_provider=lambda _:'',transport=self.transport)
        self.check('HOLD_MONITOR_TOKEN')
    def test_020_token_with_newline_holds(self):
        self.adapter=OfflineMonitorLogQuery(workspace_id=WS,token_provider=lambda _:'abc\r\nInjected',transport=self.transport)
        self.check('HOLD_MONITOR_TOKEN')
    def test_021_token_with_nonascii_holds(self):
        self.adapter=OfflineMonitorLogQuery(workspace_id=WS,token_provider=lambda _:'\u3042',transport=self.transport)
        self.check('HOLD_MONITOR_TOKEN')
    def test_022_oversize_token_holds(self):
        self.adapter=OfflineMonitorLogQuery(workspace_id=WS,token_provider=lambda _:'x'*8193,transport=self.transport)
        self.check('HOLD_MONITOR_TOKEN')
    def test_023_transport_timeout_holds(self):
        self.transport.error=TimeoutError(); self.check('HOLD_MONITOR_TRANSPORT')
    def test_024_transport_exception_holds_without_leak(self):
        self.transport.error=RuntimeError('private credential leaked')
        self.assertNotIn('credential',str(self.check('HOLD_MONITOR_TRANSPORT')))
    def test_025_401_forbidden_holds(self):
        self.transport.response=MonitorResponse(401,b'{}'); self.check('HOLD_MONITOR_HTTP')
    def test_026_403_forbidden_holds(self):
        self.transport.response=MonitorResponse(403,b'{}'); self.check('HOLD_MONITOR_HTTP')
    def test_027_429_rate_limited_holds_no_retry(self):
        self.transport.response=MonitorResponse(429,b'{}'); self.check('HOLD_MONITOR_HTTP')
        self.assertEqual(len(self.transport.calls),1)
    def test_028_500_backend_error_holds(self):
        self.transport.response=MonitorResponse(500,b'{}'); self.check('HOLD_MONITOR_HTTP')
    def test_029_302_redirect_holds(self):
        self.transport.response=MonitorResponse(302,b'{}'); self.check('HOLD_MONITOR_HTTP')
    def test_030_206_partial_response_holds(self):
        self.transport.response=MonitorResponse(206,b'{}'); self.check('HOLD_MONITOR_HTTP')
    def test_031_wrong_response_type_holds(self):
        self.transport.response={'status':200,'body':b'{}'}; self.check('HOLD_MONITOR_RESPONSE')
    def test_032_empty_body_holds(self):
        self.transport.response=MonitorResponse(200,b''); self.check('HOLD_MONITOR_RESPONSE')
    def test_033_oversized_body_holds(self):
        self.transport.response=MonitorResponse(200,b'x'*(MAX_RESPONSE+1)); self.check('HOLD_MONITOR_RESPONSE')
    def test_034_invalid_utf8_holds(self):
        self.transport.response=MonitorResponse(200,b'\xff'); self.check('HOLD_MONITOR_RESPONSE')
    def test_035_invalid_json_holds(self):
        self.transport.response=MonitorResponse(200,b'{bad'); self.check('HOLD_MONITOR_RESPONSE')
    def test_036_duplicate_json_keys_holds(self):
        self.transport.response=MonitorResponse(200,b'{"tables":[],"tables":[]}')
        self.check('HOLD_MONITOR_RESPONSE')
    def test_037_partial_error_200_holds(self):
        body=make_envelope(self.row);body['error']={'code':'PartialError'}
        self.transport.response=MonitorResponse(200,json.dumps(body).encode()); self.check('HOLD_MONITOR_RESPONSE')
    def test_038_empty_tables_holds(self):
        self.transport.response=MonitorResponse(200,b'{"tables":[]}'); self.check('HOLD_MONITOR_RESPONSE')
    def test_039_two_tables_holds(self):
        body=make_envelope(self.row);body['tables'].append(copy.deepcopy(body['tables'][0]))
        self.transport.response=MonitorResponse(200,json.dumps(body).encode()); self.check('HOLD_MONITOR_RESPONSE')
    def test_040_wrong_table_name_holds(self):
        body=make_envelope(self.row);body['tables'][0]['name']='OTHER'
        self.transport.response=MonitorResponse(200,json.dumps(body).encode()); self.check('HOLD_MONITOR_RESPONSE')
    def test_041_missing_column_holds(self):
        body=make_envelope(self.row);body['tables'][0]['columns'].pop()
        self.transport.response=MonitorResponse(200,json.dumps(body).encode()); self.check('HOLD_MONITOR_RESPONSE')
    def test_042_duplicate_column_holds(self):
        body=make_envelope(self.row);body['tables'][0]['columns'][0]['name']='TenantId'
        self.transport.response=MonitorResponse(200,json.dumps(body).encode()); self.check('HOLD_MONITOR_RESPONSE')
    def test_043_wrong_column_type_holds(self):
        body=make_envelope(self.row);body['tables'][0]['columns'][0]['type']='datetime'
        self.transport.response=MonitorResponse(200,json.dumps(body).encode()); self.check('HOLD_MONITOR_RESPONSE')
    def test_044_short_row_holds(self):
        body=make_envelope(self.row);body['tables'][0]['rows'][0].pop()
        self.transport.response=MonitorResponse(200,json.dumps(body).encode()); self.check('HOLD_MONITOR_RESPONSE')
    def test_045_null_cell_holds(self):
        body=make_envelope(self.row);body['tables'][0]['rows'][0][0]=None
        self.transport.response=MonitorResponse(200,json.dumps(body).encode()); self.check('HOLD_MONITOR_RESPONSE')
    def test_046_cell_oversize_holds(self):
        body=make_envelope(self.row);body['tables'][0]['rows'][0][0]='a'*1025
        self.transport.response=MonitorResponse(200,json.dumps(body).encode()); self.check('HOLD_MONITOR_RESPONSE')
    def test_047_no_matching_log_holds(self):
        body=make_envelope(self.row);body['tables'][0]['rows']=[]
        self.transport.response=MonitorResponse(200,json.dumps(body).encode()); self.check('HOLD_LOG_MISSING')
    def test_048_two_matching_rows_holds(self):
        body=make_envelope(self.row);body['tables'][0]['rows'].append(body['tables'][0]['rows'][0])
        self.transport.response=MonitorResponse(200,json.dumps(body).encode()); self.check('HOLD_LOG_AMBIGUOUS')
    def test_049_more_than_8_rows_holds(self):
        body=make_envelope(self.row);body['tables'][0]['rows'] *= 9
        self.transport.response=MonitorResponse(200,json.dumps(body).encode()); self.check('HOLD_MONITOR_RESPONSE')
    def test_050_wrong_storage_account_holds(self):
        body=make_envelope(dict(self.row,StorageAccountName='forged'))
        self.transport.response=MonitorResponse(200,json.dumps(body).encode()); self.check('HOLD_LOG_BINDING')
    def test_051_wrong_scan_result_holds(self):
        body=make_envelope(dict(self.row,ScanResultType='Malicious'))
        self.transport.response=MonitorResponse(200,json.dumps(body).encode()); self.check('HOLD_LOG_NOT_CLEAN')
    def test_052_wrong_resource_holds(self):
        body=make_envelope(dict(self.row,_ResourceId='fake'))
        self.transport.response=MonitorResponse(200,json.dumps(body).encode()); self.check('HOLD_LOG_ORIGIN')
    def test_053_wrong_correlation_holds(self):
        body=make_envelope(dict(self.row,CorrelationId='forged'))
        self.transport.response=MonitorResponse(200,json.dumps(body).encode()); self.check('HOLD_LOG_BINDING')
    def test_054_bad_scan_time_holds(self):
        body=make_envelope(dict(self.row,ScanFinishedTimeUtc='invalid'))
        self.transport.response=MonitorResponse(200,json.dumps(body).encode()); self.check('HOLD_LOG_TIME')
    def test_055_invalid_workspace_constructor(self):
        with self.assertRaises(ValueError):
            OfflineMonitorLogQuery(workspace_id='../other',token_provider=self.token_provider,transport=self.transport)
    def test_056_missing_transport_constructor(self):
        with self.assertRaises(ValueError):
            OfflineMonitorLogQuery(workspace_id=WS,token_provider=self.token_provider,transport=None)
    def test_057_missing_token_provider_constructor(self):
        with self.assertRaises(ValueError):
            OfflineMonitorLogQuery(workspace_id=WS,token_provider=None,transport=self.transport)
    def test_058_t132_empty_status_holds(self):
        result=self.adapter.reconcile(self.binding,None,now=NOW)
        self.assertEqual(result['state'],'HOLD_MONITOR_T132')
        self.assertFalse(result['document_release_authorized'])
    def test_059_token_provider_not_called_on_broken_binding(self):
        self.check('HOLD_MONITOR_BINDING',binding='bad')
        self.assertFalse(self.audiences)
    def test_060_unauthorized_status_is_not_clean(self):
        self.transport.response=MonitorResponse(403,b'{"error":"AuthorizationFailed"}')
        self.assertFalse(self.check('HOLD_MONITOR_HTTP')['log_correlated'])


if __name__ == '__main__':
    unittest.main()
