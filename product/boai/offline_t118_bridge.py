"""T143: inspect REAL T118 SQLite layout against T137/T140/T142 mock gates.

No production API/Worker interception, Azure/Entra/Defender identity, release,
indexing, blob moves or broker settlement. All inputs are offline test fixtures.
A matched snapshot remains HOLD_T118_GATE_NOT_WIRED, not authorization.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import re
import sqlite3

from .source_version_gate import CasePin
from .evidence_chain import OfflineEvidenceChain
from .cross_surface_guard import OfflineCrossSurfaceGuard, OfflineTicket, SURFACE_ACTIONS
from . import provisional_classification as draft

_HEX32 = re.compile(r'[0-9a-f]{32}\Z')
_HEX64 = re.compile(r'[0-9a-f]{64}\Z')
_REQUIRED_DOC = frozenset({
    'id', 'department', 'owner', 'filename', 'content', 'content_sha256',
    'status', 'version', 'preview256', 'preview5120', 'created_at', 'updated_at',
})
_REQUIRED_ACTOR = frozenset({'id', 'department', 'role', 'synthetic', 'active'})
_REQUIRED_ACL = frozenset({'doc_id', 'actor_id', 'permission'})
_REQUIRED_JOB = frozenset({
    'id', 'doc_id', 'source_version', 'status', 'attempts', 'lease_token',
    'lease_until', 'outcome', 'created_at',
})
_ACTIONS = frozenset({'release_document', 'copy_to_processed', 'index_for_search',
    'create_summary', 'mark_scan_clean', 'complete_broker_message',
    'auto_redrive_dlq', 'offer_download', 'delete_document', 'edit_tags'})


def _out(state, reason='', *, t118_match=False, mock_evidence='NOT_RUN',
         policy='NOT_RUN', receipt_head=None, source_hash=None):
    return {
        'state': state, 'reason': reason[:120],
        't118_source_snapshot_matches': t118_match,
        't140_mock_evidence_state': mock_evidence,
        't142_mock_policy_state': policy,
        'local_receipt_head': receipt_head,
        't118_source_sha256': source_hash,
        't118_web_api_worker_intercepted': False,
        't127_t132_live_adapters_integrated': False,
        't118_database_modified': False,
        'authorization_granted': False, 'publisher_attested': False,
        'defender_verified_clean': False, 'document_release_authorized': False,
        'search_index_authorized': False, 'summarization_authorized': False,
        'download_authorized': False, 'broker_settlement_authorized': False,
        'automatic_dlq_redrive': False, 'business_policy_approved': False,
        'document_state': 'PENDING_SCAN', 'formal_st': '0/20',
        'azure_environment_verified': False, 'release': 'NO_GO',
        'evidence_scope': 'OFFLINE_T118_SQLITE_TO_T140_T142_BRIDGE',
    }


@dataclass(frozen=True)
class LocalDocumentLink:
    """Explicit untrusted local-case association, never a cryptographic identity."""
    local_document_id: str
    local_document_version: int
    local_owner_id: str
    local_department: int
    mock_document_id: str
    source_sha256: str

    def __post_init__(self):
        if (not isinstance(self.local_document_id, str)
            or not _HEX32.fullmatch(self.local_document_id)
            or type(self.local_document_version) is not int or self.local_document_version < 1
            or draft.actor_slot(self.local_owner_id) is None
            or type(self.local_department) is not int or not 1 <= self.local_department <= 14
            or draft.actor_slot(self.local_owner_id)[0] != self.local_department
            or not isinstance(self.mock_document_id, str)
            or not self.mock_document_id.startswith('DOC-')
            or not isinstance(self.source_sha256, str)
            or not _HEX64.fullmatch(self.source_sha256)):
            raise ValueError('invalid local document map')


def _columns(db, table):
    return {r[1] for r in db.execute('PRAGMA table_info(' + table + ')')}


def _fetch_one(db, sql, args):
    cur = db.execute(sql, args)
    data = cur.fetchone()
    return None if data is None else dict(zip((x[0] for x in cur.description), data))


def _fetch_all(db, sql, args):
    cur = db.execute(sql, args)
    columns = [x[0] for x in cur.description]
    return [dict(zip(columns, item)) for item in cur.fetchall()]


def _take(db, link, pin):
    """Read real T118 schema. Reject all extra content-sharing ACLs as unsafe gap."""
    try:
        for name, required in (
            ('documents', _REQUIRED_DOC), ('actors', _REQUIRED_ACTOR),
            ('document_acl', _REQUIRED_ACL), ('jobs', _REQUIRED_JOB)):
            if not required.issubset(_columns(db, name)):
                return 'HOLD_T118_SCHEMA', None
        # Exactly the current T118 schema, no approved confidentiality fields.
        # A future migration needs an independently reviewed mapping.
        if 'classification' not in _columns(db, 'documents'):
            schema_gap = True
        else:
            schema_gap = False
        row = _fetch_one(db, 'SELECT * FROM documents WHERE id=?',
                         (link.local_document_id,))
        if row is None:
            return 'HOLD_T118_DOCUMENT_MISSING', None
        if (row['id'] != link.local_document_id or row['department'] != link.local_department
            or row['owner'] != link.local_owner_id or row['version'] != link.local_document_version
            or row['status'] != 'PENDING_DEV_SCAN'
            or row['content_sha256'] != link.source_sha256
            or row['content_sha256'] != pin.source_sha256):
            return 'HOLD_T118_DOCUMENT_CHANGED', None
        raw = row['content']
        if (not isinstance(raw, bytes) or not raw or len(raw) != pin.source_size
            or hashlib.sha256(raw).hexdigest() != pin.source_sha256):
            return 'HOLD_T118_SOURCE_CHANGED', None
        actor = _fetch_one(db, 'SELECT * FROM actors WHERE id=?',
                           (link.local_owner_id,))
        expected = draft.actor_slot(link.local_owner_id)
        if (actor is None or actor['active'] != 1 or actor['synthetic'] != 1
            or (actor['department'], actor['role']) != expected):
            return 'HOLD_T118_OWNER_IDENTITY', None
        grants = _fetch_all(db, 'SELECT actor_id,permission FROM document_acl WHERE doc_id=? ORDER BY actor_id,permission',
                            (link.local_document_id,))
        if [(g['actor_id'],g['permission']) for g in grants] != [(link.local_owner_id,'READ')]:
            # T118 READ can expose content; T141 VIEW_METADATA cannot authorize it.
            return 'HOLD_T118_LEGACY_READ_ACL', None
        jobs = _fetch_all(db, 'SELECT * FROM jobs WHERE doc_id=?',
                          (link.local_document_id,))
        if (len(jobs) != 1 or jobs[0]['source_version'] != row['version']
            or jobs[0]['status'] != 'QUEUED' or jobs[0]['attempts'] != 0
            or jobs[0]['lease_token'] is not None or jobs[0]['outcome'] is not None
            or jobs[0]['lease_until'] != 0 or row['preview256'] is not None
            or row['preview5120'] is not None):
            return 'HOLD_T118_JOB_CHANGED', None
        if not schema_gap:
            return 'HOLD_T118_CLASSIFICATION_MIGRATION_UNREVIEWED', None
        material = (row['id'], row['department'], row['owner'], row['version'],
                    row['status'], row['content_sha256'],
                    tuple((g['actor_id'],g['permission']) for g in grants),
                    jobs[0]['id'],jobs[0]['status'], jobs[0]['source_version'],
                    jobs[0]['attempts'],actor['active'],actor['synthetic'])
        return 'LOCAL_T118_SNAPSHOT_MATCHED_UNATTESTED', material
    except (sqlite3.Error, ValueError, TypeError, KeyError, IndexError):
        return 'HOLD_T118_SQLITE_ERROR', None


class OfflineT118EvidenceBridge:
    """Cross-check real local T118 rows and T140/T142 offline mock evidence.

    The SQLite connection is caller supplied; this code executes only SELECT
    and PRAGMA statements against it. T140 writes to its *separate* mock ledger.
    No T118 API handler/worker is modified, so an existing unguarded route
    remains unguarded. This reference must not be installed as production IAM.
    """
    def __init__(self, t118_db: sqlite3.Connection,
                 evidence_chain: OfflineEvidenceChain,
                 policy_guard: OfflineCrossSurfaceGuard):
        if (not isinstance(t118_db, sqlite3.Connection)
            or not isinstance(evidence_chain, OfflineEvidenceChain)
            or not isinstance(policy_guard, OfflineCrossSurfaceGuard)):
            raise ValueError('real local SQLite connection and offline gates required')
        self.db = t118_db
        self.evidence = evidence_chain
        self.policy = policy_guard

    def inspect(self, link, pin, snapshot, ticket, *, surface, operation, now,
                route_policy, route_snapshot, tag_policy, tag_snapshot,
                current_quarantine_hcl, alleged_authority=None):
        if not isinstance(link, LocalDocumentLink) or not isinstance(pin, CasePin):
            return _out('HOLD_LOCAL_LINK')
        if (link.mock_document_id != 'DOC-' + pin.document_id
            or link.source_sha256 != pin.source_sha256):
            return _out('HOLD_CROSS_CASE_LINK')
        if (not isinstance(snapshot, dict) or snapshot.get('source_bytes') is None
            or not isinstance(ticket, OfflineTicket)
            or ticket.doc_id != link.mock_document_id):
            return _out('HOLD_INPUT_OR_SESSION')
        if (not isinstance(surface,str) or surface not in SURFACE_ACTIONS
            or not isinstance(operation,str) or operation not in SURFACE_ACTIONS[surface]):
            return _out('HOLD_UNSUPPORTED_SURFACE_ACTION')
        if alleged_authority is not None:
            return _out('HOLD_FORGED_AUTHORITY')
        before_state, before = _take(self.db, link, pin)
        if before_state != 'LOCAL_T118_SNAPSHOT_MATCHED_UNATTESTED':
            return _out(before_state)
        try:
            mock_document, retired = self.policy._doc(ticket.doc_id)
        except Exception:
            return _out('HOLD_T142_UNAVAILABLE')
        if (mock_document is None or retired or mock_document.owner != link.local_owner_id
            or mock_document.department != link.local_department
            or ticket.actor_id != link.local_owner_id):
            return _out('HOLD_T142_MOCK_MAPPING')
        try:
            policy_result = self.policy.review(ticket, surface, operation, now=now)
        except Exception:
            return _out('HOLD_T142_UNAVAILABLE')
        if not isinstance(policy_result,dict):
            return _out('HOLD_T142_UNAVAILABLE')
        policy_state = policy_result.get('state','UNKNOWN')
        if (policy_result.get('authorization_granted') is not False
            or policy_result.get('document_release_authorized') is not False
            or policy_result.get('business_policy_approved') is not False
            or policy_result.get('t118_enforcement_integrated') is not False):
            return _out('HOLD_T142_ESCALATION', policy=policy_state)
        if not (policy_state == 'DRAFT_MATCH_DENIED'
                or policy_state.startswith('HOLD_DRAFT_')):
            return _out('HOLD_T142_REJECTED', policy=policy_state)
        try:
            result = self.evidence.evaluate(pin, snapshot, route_policy=route_policy,
                        route_snapshot=route_snapshot,tag_policy=tag_policy,
                        tag_snapshot=tag_snapshot,now=now,
                        current_quarantine_hcl=current_quarantine_hcl)
        except Exception:
            return _out('HOLD_T140_UNAVAILABLE',policy=policy_state)
        if not isinstance(result,dict):
            return _out('HOLD_T140_UNAVAILABLE',policy=policy_state)
        state = result.get('state','UNKNOWN')
        after_state, after = _take(self.db, link, pin)
        if after_state != before_state or before != after:
            return _out('HOLD_T118_RACE_OR_MUTATION',mock_evidence=state,
                        policy=policy_state)
        if (state != 'EVIDENCE_CHAINED_UNATTESTED_DESIGN_HOLD'
            or result.get('document_release_authorized') is not False
            or result.get('publisher_attested') is not False
            or result.get('search_index_authorized') is not False):
            return _out('HOLD_T140_EVIDENCE',t118_match=True,
                        mock_evidence=state,policy=policy_state)
        return _out('HOLD_T118_GATE_NOT_WIRED',
                    'local T118 record matches mock case but HTTP/Worker is not gated',
                    t118_match=True,mock_evidence=state,policy=policy_state,
                    receipt_head=result.get('receipt_head_sha256'),
                    source_hash=pin.source_sha256)

    def attempt_effect(self, action, executor, *args, **kwargs):
        """Never invoke supplied executors; even a successful inspection cannot permit effects."""
        if not isinstance(action, str) or action not in _ACTIONS:
            return _out('HOLD_UNKNOWN_ACTION')
        if not callable(executor):
            return _out('HOLD_EXECUTOR_INVALID')
        result = self.inspect(*args, **kwargs)
        return dict(result, attempted_effect=action)
