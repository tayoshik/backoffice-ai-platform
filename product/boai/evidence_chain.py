"""T140: offline-only multi-evidence reconciliation and local hash-chain receipts.

Only UNTRUSTED synthetic snapshots are evaluated. SHA-256 chaining detects
accidental/local edits against a pinned head, not a privileged full rewrite;
there is NO external immutable anchor, signature, Defender attestation,
production authorization, Azure connectivity, or document publication.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import asdict
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import stat

from .blob_tag_rights_audit import TagRightsPolicy, audit_tag_rights, audit_quarantine_hcl
from .event_route_audit import RoutePolicy, audit_delivery_route
from .fail_closed_boundary import OfflineFailClosedBoundary
from .source_version_gate import CasePin, reconcile_case

GENESIS = '0' * 64
DIGEST = re.compile(r'[a-f0-9]{64}\Z')
ACCOUNT_ARM = re.compile(r'/subscriptions/([0-9a-fA-F-]{36})/resourceGroups/[A-Za-z0-9_.()-]{1,90}/providers/Microsoft\.Storage/storageAccounts/([a-z0-9]{3,24})\Z',re.I)
MAX_RECEIPTS = 100_000
MAX_PAYLOAD_BYTES = 4096


class AuditBlocked(Exception):
    """Journal unavailability, unsafe path, integrity, or consistency failure."""


class SimulatedPowerLoss(Exception):
    """An interrupted local ledger append; no retry is authorized."""


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _canonical(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True,
                      allow_nan=False).encode('utf-8')


def _result(state, reason='', *, stages=None, seq=0, root=GENESIS):
    return {
        'state': state, 'reason': reason[:96], 'stages': stages or {},
        'receipt_sequence': seq, 'receipt_head_sha256': root,
        'publisher_attested': False, 'defender_verified_clean': False,
        'document_release_authorized': False, 'document_state': 'PENDING_SCAN',
        'search_index_authorized': False, 'summarization_authorized': False,
        'broker_settlement_authorized': False, 'automatic_dlq_redrive': False,
        'azure_environment_verified': False, 'release': 'NO_GO',
        'evidence_scope': 'OFFLINE_UNTRUSTED_SINGLE_HOST_HASH_CHAIN',
    }


def _checked(staged, state):
    if not isinstance(staged, dict) or staged.get('state') != state:
        return False
    if staged.get('document_state') != 'PENDING_SCAN':
        return False
    for flag in ('publisher_attested','defender_verified_clean',
                 'document_release_authorized','azure_environment_verified',
                 'search_index_authorized','summarization_authorized',
                 'broker_settlement_authorized','automatic_dlq_redrive',
                 'business_action_authorized','tags_immutable',
                 'etag_proves_tag_integrity'):
        if flag in staged and staged[flag] is not False:
            return False
    return all(staged.get(key) is False for key in (
        'publisher_attested','defender_verified_clean','document_release_authorized'))


def _valid_receipt_payload(payload):
    if not isinstance(payload, dict) or set(payload) != {
            'document_id','blob_version_id','case_digest','evidence_digests',
            'stages','decision','design_risk'}:
        return False
    if (not isinstance(payload['document_id'],str)
            or not isinstance(payload['blob_version_id'],str)
            or not isinstance(payload['case_digest'],str)
            or not DIGEST.fullmatch(payload['case_digest'])
            or payload['decision'] != 'UNATTESTED_DESIGN_HOLD'
            or payload['design_risk'] != 'HOLD_DESIGN_CONTENT_WRITER'):
        return False
    hashes=payload['evidence_digests']
    stages=payload['stages']
    if not isinstance(hashes,dict) or set(hashes) != {
            'source','blob','event','tags','monitor','route','rights','case'}:
        return False
    if any(not isinstance(v,str) or not DIGEST.fullmatch(v) for v in hashes.values()):
        return False
    return stages == {
        'route':'STATIC_ROUTE_CONSISTENT_UNATTESTED',
        'tag_rights':'STATIC_TAG_RIGHTS_CONSISTENT_UNATTESTED',
        'case':'EVIDENCE_BOUND_UNATTESTED_DESIGN_HOLD',
        'boundary':'HOLD_AUTHENTICITY_UNAVAILABLE'}


def _regular_file(path):
    if path.is_symlink():
        raise AuditBlocked('SYMLINK_NOT_ALLOWED')
    flags = os.O_RDWR | os.O_CREAT | getattr(os, 'O_NOFOLLOW', 0)
    try:
        fd = os.open(path, flags, 0o600)
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or stat.S_IMODE(st.st_mode) != 0o600:
                raise AuditBlocked('UNSAFE_FILE_MODE_OR_LINK')
        finally:
            os.close(fd)
    except OSError:
        raise AuditBlocked('FILE_OPEN_FAILED') from None


class OfflineReceiptChain:
    """Single-host hash-chain audit; NOT a tamper-proof or independently signed log.

    The last sequence/hash may be pinned in an externally governed location,
    but this class cannot independently authenticate that location or anchor.
    """
    def __init__(self, path):
        p = Path(path)
        if (not p.is_absolute() or not p.parent.is_dir() or p.parent.is_symlink()
                or p.parent.resolve() != p.parent or p.suffix != '.sqlite3'):
            raise AuditBlocked('UNSAFE_LEDGER_PATH')
        self.path = p
        self.lock_path = p.with_name(p.name + '.lock')
        _regular_file(self.path)
        _regular_file(self.lock_path)
        with self._locked(), self._db() as db:
            db.execute('CREATE TABLE IF NOT EXISTS audit_meta ('
                       'singleton INTEGER PRIMARY KEY CHECK(singleton=1), '
                       'last_sequence INTEGER NOT NULL, head_sha256 TEXT NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS receipts ('
                       'sequence INTEGER PRIMARY KEY, document_id TEXT NOT NULL, '
                       'version_id TEXT NOT NULL, case_digest TEXT NOT NULL, '
                       'payload_json TEXT NOT NULL, previous_sha256 TEXT NOT NULL, '
                       'entry_sha256 TEXT NOT NULL, UNIQUE(document_id,version_id))')
            if db.execute('SELECT COUNT(*) FROM audit_meta').fetchone()[0] == 0:
                # A pre-existing DB with no meta row is never auto-repaired.
                if db.execute('SELECT COUNT(*) FROM receipts').fetchone()[0]:
                    raise AuditBlocked('MISSING_META_WITH_RECEIPTS')
                db.execute('INSERT INTO audit_meta VALUES(1,0,?)', (GENESIS,))
            self._verify_in_db(db)

    @contextmanager
    def _locked(self):
        try:
            fd = os.open(self.lock_path, os.O_RDWR | getattr(os, 'O_NOFOLLOW', 0))
        except OSError:
            raise AuditBlocked('LOCK_OPEN_FAILED') from None
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or stat.S_IMODE(st.st_mode) != 0o600:
                raise AuditBlocked('LOCK_UNSAFE')
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise AuditBlocked('CONCURRENT_LEDGER_USE') from None
            yield
        finally:
            os.close(fd)

    @contextmanager
    def _db(self):
        _regular_file(self.path)
        try:
            db = sqlite3.connect(self.path, isolation_level=None, timeout=3)
            try:
                db.execute('PRAGMA journal_mode=DELETE')
                db.execute('PRAGMA synchronous=FULL')
                if db.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                    raise AuditBlocked('SQLITE_INTEGRITY_FAILURE')
                yield db
            finally:
                db.close()
        except sqlite3.DatabaseError:
            raise AuditBlocked('SQLITE_CORRUPTION_OR_IO') from None

    @staticmethod
    def _entry(seq, prev, payload):
        return _digest(b'T140-RECEIPT-v1\0' + str(seq).encode('ascii') + b'\0'
                       + prev.encode('ascii') + b'\0' + payload)

    def _verify_in_db(self, db, expected_head=None):
        meta = db.execute('SELECT singleton,last_sequence,head_sha256 FROM audit_meta').fetchall()
        if (len(meta) != 1 or meta[0][0] != 1 or type(meta[0][1]) is not int
                or meta[0][1] < 0 or not isinstance(meta[0][2], str)
                or not DIGEST.fullmatch(meta[0][2])):
            raise AuditBlocked('INVALID_LEDGER_META')
        seq = 0
        head = GENESIS
        for row in db.execute('SELECT sequence, document_id, version_id, case_digest, '
                              'payload_json, previous_sha256, entry_sha256 '
                              'FROM receipts ORDER BY sequence'):
            n, doc, version, case_hash, raw, prev, digest = row
            if type(n) is not int or n != seq + 1 or prev != head:
                raise AuditBlocked('RECEIPT_SEQUENCE_OR_LINK_TAMPERED')
            if not isinstance(raw, str) or not 1 <= len(raw.encode()) <= MAX_PAYLOAD_BYTES:
                raise AuditBlocked('RECEIPT_PAYLOAD_TAMPERED')
            try:
                parsed = json.loads(raw)
                if not _valid_receipt_payload(parsed):
                    raise ValueError('invalid receipt values')
                if _canonical(parsed).decode('utf-8') != raw:
                    raise ValueError('noncanonical')
                if (doc != parsed['document_id'] or version != parsed['blob_version_id']
                    or case_hash != parsed['case_digest']):
                    raise ValueError('altered stored columns')
            except (TypeError, ValueError, UnicodeError):
                raise AuditBlocked('RECEIPT_DATA_TAMPERED') from None
            if digest != self._entry(n, prev, raw.encode()):
                raise AuditBlocked('RECEIPT_HASH_TAMPERED')
            head, seq = digest, n
        if meta[0][1:] != (seq, head):
            raise AuditBlocked('LEDGER_TRUNCATED_OR_META_TAMPERED')
        if expected_head is not None:
            if not isinstance(expected_head, str) or not DIGEST.fullmatch(expected_head) or head != expected_head:
                raise AuditBlocked('EXTERNAL_PIN_MISMATCH')
        return seq, head

    def verify(self, *, expected_head=None):
        with self._locked(), self._db() as db:
            seq, head = self._verify_in_db(db, expected_head=expected_head)
            return {'sequence':seq,'head_sha256':head,'anchor_authenticated':False,
                    'document_release_authorized':False,'document_state':'PENDING_SCAN'}

    def append(self, pin, payload, *, fault=None):
        """Append one deterministic receipt; never retry interrupted writes.

        after_commit can result in a committed receipt and an uncertain caller.
        A repeated attempt returns HOLD_DUPLICATE, never an authorization.
        """
        if fault not in (None, 'before_commit', 'after_commit'):
            raise AuditBlocked('INVALID_FAULT_MODE')
        if not isinstance(pin, CasePin) or not isinstance(payload, dict):
            raise AuditBlocked('INVALID_RECEIPT_INPUT')
        if not _valid_receipt_payload(payload):
            raise AuditBlocked('INVALID_RECEIPT_SCHEMA')
        if payload.get('document_id') != pin.document_id or payload.get('blob_version_id') != pin.blob_version_id:
            raise AuditBlocked('RECEIPT_PIN_MISMATCH')
        raw = _canonical(payload)
        if not 1 <= len(raw) <= MAX_PAYLOAD_BYTES:
            raise AuditBlocked('RECEIPT_SIZE')
        with self._locked(), self._db() as db:
            seq, head = self._verify_in_db(db)
            existing = db.execute('SELECT payload_json FROM receipts WHERE document_id=? AND version_id=?',
                                  (pin.document_id, pin.blob_version_id)).fetchone()
            if existing is not None:
                return ('HOLD_DUPLICATE_RECEIPT' if existing[0] == raw.decode() else 'HOLD_RECEIPT_CONFLICT',seq,head)
            if seq >= MAX_RECEIPTS:
                raise AuditBlocked('RECEIPT_CAPACITY')
            next_seq = seq + 1
            entry = self._entry(next_seq, head, raw)
            try:
                db.execute('BEGIN IMMEDIATE')
                db.execute('INSERT INTO receipts VALUES(?,?,?,?,?,?,?)',
                           (next_seq, pin.document_id, pin.blob_version_id,
                            payload['case_digest'], raw.decode(), head, entry))
                db.execute('UPDATE audit_meta SET last_sequence=?,head_sha256=? WHERE singleton=1',
                           (next_seq,entry))
                if fault == 'before_commit':
                    raise SimulatedPowerLoss('BEFORE_COMMIT')
                db.commit()
            except Exception:
                if db.in_transaction:
                    db.rollback()
                raise
            if fault == 'after_commit':
                raise SimulatedPowerLoss('AFTER_COMMIT')
            return ('RECEIPT_APPENDED_UNATTESTED',next_seq,entry)


class OfflineEvidenceChain:
    """Strict synthetic T135/T136/T137/T139 cross-check with local T140 receipts.

    T139 invokes the actual T137 binder and T138 replay guard. Any failure
    remains HOLD. All inputs including alleged authority are untrusted mocks.
    """
    def __init__(self, ledger: OfflineReceiptChain, boundary: OfflineFailClosedBoundary):
        if not isinstance(ledger, OfflineReceiptChain) or not isinstance(boundary, OfflineFailClosedBoundary):
            raise ValueError('receipt chain and offline T139 boundary required')
        self.ledger = ledger
        self.boundary = boundary

    def evaluate(self, pin, snapshot, *, route_policy, route_snapshot,
                 tag_policy, tag_snapshot, now, current_quarantine_hcl,
                 fault=None, boundary_fault=None, alleged_authority=None):
        if not isinstance(pin, CasePin) or not isinstance(snapshot, dict):
            return _result('HOLD_CASE_INPUT')
        if not isinstance(route_policy, RoutePolicy) or not isinstance(tag_policy, TagRightsPolicy):
            return _result('HOLD_POLICY_INPUT')
        if type(now) not in (int,float) or not math.isfinite(now):
            return _result('HOLD_CLOCK')
        if not isinstance(current_quarantine_hcl,str) or not isinstance(route_snapshot, dict) or not isinstance(tag_snapshot, dict):
            return _result('HOLD_SNAPSHOT_INPUT')
        if fault not in (None, 'before_commit','after_commit') or boundary_fault not in (None,'after_prepare'):
            return _result('HOLD_FAULT_MODE')
        # Cross-source pinning is independent of the claimed source stages.
        account_match = ACCOUNT_ARM.fullmatch(tag_policy.account_id)
        if (not account_match
            or account_match[1].lower() != pin.subscription_id.lower()
            or account_match[2].lower() != pin.account.lower()
            or pin.topic_id.lower() != route_policy.topic_id.lower()
            or pin.subscription_id.lower() != route_policy.subscription_id.lower()
            or pin.container != 'quarantine'
            or tag_policy.quarantine_id.lower() != (tag_policy.account_id+'/blobServices/default/containers/quarantine').lower()):
            return _result('HOLD_CROSS_SOURCE_IDENTITY')
        obs = tag_snapshot.get('observation')
        if (not isinstance(obs,dict) or obs.get('sourceHashBefore') != pin.source_sha256
            or obs.get('sourceHashAfter') != pin.source_sha256
            or obs.get('tagResult') != 'No threats found'):
            return _result('HOLD_CROSS_SOURCE_OBSERVATION')
        try:
            from .defender_origin_gate import _etag
            if (_etag(obs.get('etagBefore')) != _etag(pin.blob_etag)
                or _etag(obs.get('etagAfter')) != _etag(pin.blob_etag)):
                return _result('HOLD_CROSS_SOURCE_OBSERVATION')
        except (TypeError,ValueError):
            return _result('HOLD_CROSS_SOURCE_OBSERVATION')
        stages = {}
        try:
            route = audit_delivery_route(route_policy, route_snapshot)
            stages['route'] = route.get('state','UNKNOWN')
            if not _checked(route,'STATIC_ROUTE_CONSISTENT_UNATTESTED'):
                return _result('HOLD_ROUTE_EVIDENCE',stages=stages)
            rights = audit_tag_rights(tag_policy, tag_snapshot)
            stages['tag_rights'] = rights.get('state','UNKNOWN')
            if not _checked(rights,'STATIC_TAG_RIGHTS_CONSISTENT_UNATTESTED'):
                return _result('HOLD_TAG_RIGHTS_EVIDENCE',stages=stages)
            case = reconcile_case(pin,snapshot,now=now,current_quarantine_hcl=current_quarantine_hcl)
            stages['case'] = case.get('state','UNKNOWN')
            if not _checked(case,'EVIDENCE_BOUND_UNATTESTED_DESIGN_HOLD') or case.get('design_review') != 'HOLD_DESIGN_CONTENT_WRITER':
                return _result('HOLD_CASE_EVIDENCE',stages=stages)
            # T139 real code writes ONLY a local T138 replay candidate, and
            # denies all business-action side effects. No authenticated scanner.
            boundary = self.boundary.inspect(pin,snapshot,now=now,
                        current_quarantine_hcl=current_quarantine_hcl,fault=boundary_fault)
            stages['boundary'] = boundary.get('state','UNKNOWN')
            if not _checked(boundary,'HOLD_AUTHENTICITY_UNAVAILABLE') or boundary.get('ledger_state') != 'CANDIDATE_RECORDED_UNATTESTED':
                return _result('HOLD_BOUNDARY_EVIDENCE',stages=stages)
            # Protect receipts against a late probe/case identity change.
            if not _checked(reconcile_case(pin,snapshot,now=now,
                    current_quarantine_hcl=current_quarantine_hcl), 'EVIDENCE_BOUND_UNATTESTED_DESIGN_HOLD'):
                return _result('HOLD_LATE_CASE_CHANGE',stages=stages)
            evidence_digests = {
                'source': _digest(snapshot['source_bytes']),
                'blob': _digest(snapshot['blob_bytes']),
                'event': _digest(snapshot['event_json']),
                'tags': _digest(_canonical([snapshot['tags_before'],snapshot['tags_after']])),
                'monitor': _digest(_canonical([snapshot['monitor'],snapshot['log_rows']])),
                'route': _digest(_canonical(route_snapshot)),
                'rights': _digest(_canonical(tag_snapshot)),
                'case': _digest(_canonical([snapshot['document'],snapshot['outbox'],snapshot['inbox']])),
            }
            case_digest = _digest(_canonical(asdict(pin)))
            body = {
                'document_id': pin.document_id,'blob_version_id': pin.blob_version_id,
                'case_digest': case_digest,'evidence_digests': evidence_digests,
                'stages': stages, 'decision':'UNATTESTED_DESIGN_HOLD',
                'design_risk':'HOLD_DESIGN_CONTENT_WRITER',
            }
            state, seq, root = self.ledger.append(pin,body,fault=fault)
        except SimulatedPowerLoss:
            return _result('HOLD_RECEIPT_COMMIT_UNCERTAIN',stages=stages)
        except Exception:
            return _result('HOLD_LEDGER_OR_EVIDENCE_EXCEPTION',stages=stages)
        if state != 'RECEIPT_APPENDED_UNATTESTED':
            return _result(state,stages=stages,seq=seq,root=root)
        return _result('EVIDENCE_CHAINED_UNATTESTED_DESIGN_HOLD',
                       'local hash chain records only synthetic untrusted evidence',
                       stages=stages,seq=seq,root=root)
