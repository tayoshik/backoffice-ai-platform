"""T134: bounded, offline-only Azure Monitor log-query transport contract.

INVARIANT: No real HTTP client, credentials or Azure resources are supplied.
Even perfectly matching simulated logs are CORROBORATED_UNATTESTED and NEVER
Defender publisher attestation or authorization to release a document.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import re
from typing import Callable

from .defender_origin_gate import OriginBinding, evaluate_origin

HOST = 'https://api.loganalytics.azure.com'
TOKEN_AUDIENCE = 'https://api.loganalytics.io/'
TIMESPAN = 'PT24H'
MAX_RESPONSE = 131072
MAX_ROWS = 8
FIELDS = (
    'Type', 'StorageAccountName', 'ScannedObjectUri', 'ScannedObjectEtag',
    'CorrelationId', 'ScanFinishedTimeUtc', 'ScanResultType', 'TimeGenerated',
    '_ResourceId', '_SubscriptionId', 'TenantId',
)
WORKSPACE = re.compile(r'[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\Z')
SAFE_CORRELATION = re.compile(r'[A-Za-z0-9_-]{1,128}\Z')


@dataclass(frozen=True)
class MonitorResponse:
    status: int
    body: bytes


def _hold(code: str, reason: str) -> dict:
    return {'state': code, 'reason': reason, 'log_correlated': False,
            'publisher_attested': False, 'defender_verified_clean': False,
            'document_release_authorized': False, 'document_state': 'PENDING_SCAN',
            'evidence_scope': 'OFFLINE_UNTRUSTED_FIXTURE'}


def _unique_pairs(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise ValueError('duplicate JSON key')
        out[key] = value
    return out


def parse_monitor_response(response: MonitorResponse) -> list[dict]:
    """Decode one complete tabular result; reject partial/truncated/ambiguous data."""
    if not isinstance(response, MonitorResponse) or type(response.status) is not int or response.status != 200:
        raise ValueError('query HTTP status is not 200')
    if not isinstance(response.body, bytes) or not 1 <= len(response.body) <= MAX_RESPONSE:
        raise ValueError('query response size invalid')
    try:
        root = json.loads(response.body.decode('utf-8'), object_pairs_hook=_unique_pairs)
    except (ValueError, UnicodeDecodeError, RecursionError):
        raise ValueError('invalid response JSON') from None
    if not isinstance(root, dict) or set(root) != {'tables'}:
        raise ValueError('partial, error, or unexpected query response')
    tables = root['tables']
    if not isinstance(tables, list) or len(tables) != 1:
        raise ValueError('expected exactly one table')
    table = tables[0]
    if not isinstance(table, dict) or set(table) != {'name', 'columns', 'rows'} or table['name'] != 'PrimaryResult':
        raise ValueError('unknown table')
    columns = table['columns']
    if not isinstance(columns, list) or len(columns) != len(FIELDS):
        raise ValueError('wrong column count')
    names = []
    for col in columns:
        if not isinstance(col, dict) or set(col) != {'name', 'type'}:
            raise ValueError('invalid column metadata')
        name = col['name']
        expected_type = 'datetime' if name in ('TimeGenerated', 'ScanFinishedTimeUtc') else 'string'
        if name not in FIELDS or col['type'] != expected_type or name in names:
            raise ValueError('invalid or duplicated column')
        names.append(name)
    rows = table['rows']
    if not isinstance(rows, list) or len(rows) > MAX_ROWS:
        raise ValueError('ambiguous or excessive rows')
    result = []
    for values in rows:
        if (not isinstance(values, list) or len(values) != len(names)
            or any(not isinstance(v, str) or len(v) > 1024 for v in values)):
            raise ValueError('invalid cell')
        result.append(dict(zip(names, values)))
    return result


class OfflineMonitorLogQuery:
    """Offline request/response contract with mandatory injected fake transport.

    Token provider and transport are INJECTED test doubles. This class never
    performs HTTP or Managed Identity acquisition itself. Never attach a live
    transport without a separate security review.
    """
    def __init__(self, *, workspace_id: str, token_provider: Callable, transport: Callable):
        if not isinstance(workspace_id, str) or not WORKSPACE.fullmatch(workspace_id):
            raise ValueError('invalid pinned workspace GUID')
        if not callable(token_provider) or not callable(transport):
            raise ValueError('offline transport and token provider required')
        self.workspace_id = workspace_id.lower()
        self.token_provider = token_provider
        self.transport = transport

    def reconcile(self, binding: OriginBinding, t132: dict, *, now: float) -> dict:
        if not isinstance(binding, OriginBinding) or binding.workspace_id.lower() != self.workspace_id:
            return _hold('HOLD_MONITOR_BINDING', 'workspace/binding does not match pinned configuration')
        if (not isinstance(t132, dict) or t132.get('state') != 'MATCHED_UNATTESTED'
            or t132.get('document_state') != 'PENDING_SCAN'
            or t132.get('publisher_attested') is not False
            or t132.get('document_release_authorized') is not False):
            return _hold('HOLD_MONITOR_T132', 'previous gate not satisfied')
        if not SAFE_CORRELATION.fullmatch(binding.correlation_id):
            return _hold('HOLD_MONITOR_BINDING', 'unsafe correlation ID')
        # Pinned grammar, no caller-provided KQL, cross-workspace, extra URL or endpoint.
        query = (
            'StorageMalwareScanningResults\n'
            f'| where CorrelationId == "{binding.correlation_id}"\n'
            f'| where StorageAccountName == "{binding.account}"\n'
            '| project ' + ', '.join(FIELDS) + '\n'
            f'| take {MAX_ROWS + 1}'
        )
        body = json.dumps({'query': query, 'timespan': TIMESPAN}, separators=(',', ':')).encode('utf-8')
        try:
            token = self.token_provider(TOKEN_AUDIENCE)
            if (not isinstance(token, str) or not 1 <= len(token) <= 8192
                or any(ord(c) < 33 or ord(c) > 126 for c in token)):
                return _hold('HOLD_MONITOR_TOKEN', 'token provider returned invalid token')
        except Exception:
            return _hold('HOLD_MONITOR_TOKEN', 'offline identity provider failed')
        url = f'{HOST}/v1/workspaces/{self.workspace_id}/query'
        headers = {'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json',
                   'Accept': 'application/json'}
        try:
            response = self.transport('POST', url, headers, body)
        except Exception:
            return _hold('HOLD_MONITOR_TRANSPORT', 'query transport failed or timed out')
        if not isinstance(response, MonitorResponse) or type(response.status) is not int:
            return _hold('HOLD_MONITOR_RESPONSE', 'invalid HTTP response type')
        if response.status != 200:
            return _hold('HOLD_MONITOR_HTTP', 'non-200 status; no retry or redirect')
        try:
            rows = parse_monitor_response(response)
        except ValueError:
            return _hold('HOLD_MONITOR_RESPONSE', 'partial, malformed, or ambiguous results')
        return evaluate_origin(binding, t132, rows, now=now)
