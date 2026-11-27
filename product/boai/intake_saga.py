"""T129 offline reference for a fail-closed Blob -> Cosmos Document/Outbox saga.

Bounded evidence only. No cross-service ACID promise, no automatic Blob DELETE,
no automatic second Cosmos POST after a possibly delivered attempt, no scan pass.
Python stdlib only; NOT connected to the T118 local Web/API/Worker product.
"""
from __future__ import annotations

from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import stat

from .azure_rest import ProtocolBlocked, CosmosRest, _ID
from .blob_blocks import BlobBlockUpload, _validate_plan

_STATES = frozenset({'REGISTERED', 'BLOB_IN_FLIGHT', 'BLOB_VERIFIED',
                     'COSMOS_ATTEMPTED', 'REVIEW_REQUIRED', 'COMMITTED_VERIFIED'})
_BLOB_OK = frozenset({'READBACK_SHA256_VERIFIED_OFFLINE_PROTOCOL',
                      'ALREADY_COMMITTED_READBACK_VERIFIED_OFFLINE_PROTOCOL'})
_PROGRESS_DOC = frozenset({'PENDING_SCAN', 'SCAN_APPROVED', 'SCAN_REJECTED'})
_PROGRESS_EVENT = frozenset({'PENDING_DISPATCH', 'DISPATCHED'})


def _json(value):
    try:
        return json.dumps(value, ensure_ascii=True, sort_keys=True,
                          separators=(',', ':'), allow_nan=False)
    except (TypeError, ValueError):
        raise ProtocolBlocked('SAGA_INPUT_NOT_JSON') from None


def _case_binding(blob, plan, partition_key, document, outbox):
    _validate_plan(plan)
    CosmosRest._document_outbox_inputs(partition_key, document, outbox)
    account = blob.host.removesuffix('.blob.core.windows.net')
    expected = {'blobId': plan['blob_id'], 'blobSize': plan['size'],
                'uploadId': plan['upload_id'], 'storageAccount': account,
                'blobContainer': blob.container,
                'contentSha256': plan['source_sha256']}
    for row in (document, outbox):
        for key, value in expected.items():
            if type(row.get(key)) is not type(value) or row.get(key) != value:
                raise ProtocolBlocked('SAGA_BLOB_COSMOS_BINDING_MISMATCH')
    # outbox event must never claim that the Blob has passed malware scanning.
    if document.get('status') != 'PENDING_SCAN' or outbox.get('status') != 'PENDING_DISPATCH':
        raise ProtocolBlocked('SAGA_SCAN_GATE_BYPASS')
    return {'plan': plan, 'partition_key': partition_key,
            'document': document, 'outbox': outbox,
            'account': account, 'container': blob.container}


class DurableIntakeSaga:
    """Local SQLite journal and one-process-at-a-time coordinator for offline tests.

    Only a stable caller-supplied case_id identifies a write intent. The journal
    stores immutable content hashes and metadata, not original file bytes.
    As soon as a COSMOS_ATTEMPTED intent is durable, NO further Cosmos POST is
    permitted for that case, even if the process crashes before the HTTP call.
    """
    def __init__(self, journal_path, blob: BlobBlockUpload, cosmos: CosmosRest):
        self.blob, self.cosmos = blob, cosmos
        p = Path(journal_path)
        if not p.name or not p.parent.is_dir() or p.parent.is_symlink() or p.is_symlink():
            raise ProtocolBlocked('SAGA_JOURNAL_PATH_UNSAFE')
        if not hasattr(os, 'O_NOFOLLOW'):
            raise ProtocolBlocked('SAGA_SAFE_FILE_OPEN_UNAVAILABLE')
        self.path = p
        self.lock_path = p.with_name(p.name + '.lock')
        self._secure_create(p)
        self._secure_create(self.lock_path)
        with self._db() as db:
            db.execute('CREATE TABLE IF NOT EXISTS cases ('
                       'case_id TEXT PRIMARY KEY, binding TEXT NOT NULL, '
                       'fingerprint TEXT NOT NULL, state TEXT NOT NULL, revision INTEGER NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS case_claims ('
                       'resource_key TEXT PRIMARY KEY, case_id TEXT NOT NULL)')

    @staticmethod
    def _secure_create(path):
        try:
            fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        except FileExistsError:
            try:
                s = path.lstat()
            except OSError:
                raise ProtocolBlocked('SAGA_JOURNAL_PATH_UNSAFE') from None
            if not stat.S_ISREG(s.st_mode) or stat.S_IMODE(s.st_mode) != 0o600:
                raise ProtocolBlocked('SAGA_JOURNAL_PERMISSIONS_UNSAFE')
            return
        except OSError:
            raise ProtocolBlocked('SAGA_JOURNAL_CREATE_DENIED') from None
        else:
            os.close(fd)

    @contextmanager
    def _db(self):
        try:
            db = sqlite3.connect(str(self.path), timeout=5, isolation_level=None)
            db.execute('PRAGMA synchronous=FULL')
            db.execute('PRAGMA journal_mode=DELETE')
        except sqlite3.Error:
            raise ProtocolBlocked('SAGA_JOURNAL_UNAVAILABLE') from None
        try:
            yield db
        finally:
            db.close()

    @contextmanager
    def _locked(self):
        fd = os.open(self.lock_path, os.O_RDWR | os.O_NOFOLLOW | getattr(os,'O_CLOEXEC',0))
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise ProtocolBlocked('SAGA_LOCK_UNSAFE')
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise ProtocolBlocked('SAGA_CONCURRENT_RUN_DENIED') from None
            yield
        finally:
            os.close(fd)

    def register(self, case_id, plan, partition_key, document, outbox):
        if not isinstance(case_id, str) or not _ID.fullmatch(case_id):
            raise ProtocolBlocked('SAGA_CASE_ID_INVALID')
        binding = _case_binding(self.blob, plan, partition_key, document, outbox)
        raw = _json(binding)
        fingerprint = hashlib.sha256(raw.encode('ascii')).hexdigest()
        with self._locked(), self._db() as db:
            db.execute('BEGIN IMMEDIATE')
            existing = db.execute('SELECT fingerprint, state FROM cases WHERE case_id=?',
                                  (case_id,)).fetchone()
            if existing:
                if existing[0] != fingerprint:
                    db.rollback()
                    raise ProtocolBlocked('SAGA_CASE_REBIND_DENIED')
                db.commit()
                return {'case_id': case_id, 'state': existing[1], 'new': False}
            # Journal-level unique claims stop separate local case IDs from
            # racing to write the same Blob or Cosmos document/outbox IDs.
            keys = (
                f"blob:{self.blob.host}/{self.blob.container}/{plan['blob_id']}",
                f"cosmos:{self.cosmos.host}{self.cosmos.path}/{partition_key}/{document['id']}",
                f"cosmos:{self.cosmos.host}{self.cosmos.path}/{partition_key}/{outbox['id']}",
            )
            try:
                for key in keys:
                    db.execute('INSERT INTO case_claims VALUES (?, ?)', (key, case_id))
                db.execute('INSERT INTO cases VALUES (?, ?, ?, ?, 0)',
                           (case_id, raw, fingerprint, 'REGISTERED'))
            except sqlite3.IntegrityError:
                db.rollback()
                raise ProtocolBlocked('SAGA_RESOURCE_ALREADY_CLAIMED') from None
            db.commit()
            return {'case_id': case_id, 'state': 'REGISTERED', 'new': True}

    @staticmethod
    def _row(db, case_id):
        if not isinstance(case_id, str) or not _ID.fullmatch(case_id):
            raise ProtocolBlocked('SAGA_CASE_ID_INVALID')
        row = db.execute('SELECT binding, fingerprint, state, revision FROM cases WHERE case_id=?',
                         (case_id,)).fetchone()
        if row is None:
            raise ProtocolBlocked('SAGA_CASE_UNKNOWN')
        raw, fp, state, rev = row
        if not isinstance(raw, str) or hashlib.sha256(raw.encode('ascii')).hexdigest() != fp or state not in _STATES:
            raise ProtocolBlocked('SAGA_JOURNAL_CORRUPT')
        try:
            binding = json.loads(raw)
        except ValueError:
            raise ProtocolBlocked('SAGA_JOURNAL_CORRUPT') from None
        return binding, state, rev

    @staticmethod
    def _transition(db, case_id, from_state, to_state):
        if from_state not in _STATES or to_state not in _STATES:
            raise ProtocolBlocked('SAGA_STATE_INVALID')
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('UPDATE cases SET state=?, revision=revision+1 '
                         'WHERE case_id=? AND state=?', (to_state, case_id, from_state))
        if row.rowcount != 1:
            db.rollback()
            raise ProtocolBlocked('SAGA_STATE_CHANGED')
        db.commit()

    def verified_binding(self, case_id):
        """Recheck the complete durable source and both remote identities.

        Calling code may build a dispatch intent only after T129 has finished.
        This is not proof of malware clearance, message delivery, or real Azure.
        """
        with self._locked(), self._db() as db:
            binding, state, _ = self._row(db, case_id)
            if state != 'COMMITTED_VERIFIED':
                raise ProtocolBlocked('SAGA_NOT_VERIFIED_FOR_DISPATCH')
            _case_binding(self.blob, binding['plan'], binding['partition_key'],
                          binding['document'], binding['outbox'])
            self._blob_verify_readonly(binding)
            self._cosmos_verify_readonly(binding)
            return json.loads(_json(binding))

    def status(self, case_id):
        with self._db() as db:
            _, state, rev = self._row(db, case_id)
            return {'case_id': case_id, 'journal_state': state, 'revision': rev,
                    'remote_reverified': False, 'production_ready': False}

    def _blob_verify_readonly(self, binding):
        plan = binding['plan']
        head = self.blob._head(plan['blob_id'])
        if head is None:
            raise ProtocolBlocked('SAGA_BLOB_NOT_VISIBLE')
        result = self.blob._verify_readback(plan['blob_id'], plan, head)
        if (not isinstance(result, dict) or result.get('blob_id') != plan['blob_id'] or
                result.get('source_sha256') != plan['source_sha256'] or
                result.get('size') != plan['size']):
            raise ProtocolBlocked('SAGA_BLOB_READBACK_UNVERIFIED')
        return result

    def _cosmos_verify_readonly(self, binding):
        pk = binding['partition_key']
        document, outbox = binding['document'], binding['outbox']
        rdoc = self.cosmos.get_optional_metadata(partition_key=pk, doc_id=document['id'])
        rout = self.cosmos.get_optional_metadata(partition_key=pk, doc_id=outbox['id'])
        if rdoc is None and rout is None:
            raise ProtocolBlocked('SAGA_COSMOS_PAIR_NOT_VISIBLE')
        if rdoc is None or rout is None:
            raise ProtocolBlocked('SAGA_COSMOS_PARTIAL_PAIR')
        for expected, got, states in ((document, rdoc, _PROGRESS_DOC), (outbox, rout, _PROGRESS_EVENT)):
            if not isinstance(got, dict):
                raise ProtocolBlocked('SAGA_COSMOS_PAIR_MISMATCH')
            for key, value in expected.items():
                if key == 'status':
                    continue
                if type(got.get(key)) is not type(value) or got.get(key) != value:
                    raise ProtocolBlocked('SAGA_COSMOS_PAIR_MISMATCH')
            if got.get('status') not in states:
                raise ProtocolBlocked('SAGA_COSMOS_STATE_UNEXPECTED')
        return True

    def _reconcile(self, db, case_id, binding, state):
        try:
            self._blob_verify_readonly(binding)
            self._cosmos_verify_readonly(binding)
        except ProtocolBlocked as exc:
            # Absence observed on one read is never proof an earlier POST failed.
            if state == 'COMMITTED_VERIFIED':
                self._transition(db, case_id, state, 'REVIEW_REQUIRED')
            return {'case_id': case_id, 'state': 'MANUAL_REVIEW_OR_RECHECK',
                    'reason': str(exc), 'cosmos_posts': 0, 'blob_deletes': 0}
        if state != 'COMMITTED_VERIFIED':
            self._transition(db, case_id, state, 'COMMITTED_VERIFIED')
        return {'case_id': case_id, 'state': 'BLOB_AND_COSMOS_REVERIFIED_OFFLINE_ONLY',
                'cosmos_posts': 0, 'blob_deletes': 0, 'scan_clean': False,
                'production_ready': False}

    def resume(self, case_id, source_path):
        """At most one Cosmos POST in the entire durable lifetime of a case.

        A crash immediately after persisting COSMOS_ATTEMPTED is deliberately
        not retried, even when no network call was made. Human-controlled
        case recreation with a new identity is an OUT-OF-SCOPE workflow.
        """
        with self._locked(), self._db() as db:
            binding, state, _ = self._row(db, case_id)
            _case_binding(self.blob, binding['plan'], binding['partition_key'],
                          binding['document'], binding['outbox'])
            if state in ('COSMOS_ATTEMPTED', 'REVIEW_REQUIRED', 'COMMITTED_VERIFIED'):
                return self._reconcile(db, case_id, binding, state)
            if state == 'REGISTERED':
                self._transition(db, case_id, state, 'BLOB_IN_FLIGHT')
                state = 'BLOB_IN_FLIGHT'
            if state == 'BLOB_IN_FLIGHT':
                result = self.blob.resume_upload(source_path, binding['plan'])
                if (not isinstance(result, dict) or result.get('state') not in _BLOB_OK or
                        result.get('source_sha256') != binding['plan']['source_sha256'] or
                        result.get('blob_id') != binding['plan']['blob_id'] or
                        result.get('size') != binding['plan']['size']):
                    raise ProtocolBlocked('SAGA_BLOB_PROOF_INVALID')
                self._transition(db, case_id, state, 'BLOB_VERIFIED')
                state = 'BLOB_VERIFIED'
            # Even if restored from a BLOB_VERIFIED crash, prove source is intact
            # before attempting Cosmos write. Both reads are nonmutating.
            self._blob_verify_readonly(binding)
            self._transition(db, case_id, state, 'COSMOS_ATTEMPTED')
            # Intent persisted BEFORE external POST, even if this process crashes.
            try:
                self.cosmos.atomic_document_outbox(
                    partition_key=binding['partition_key'], document=binding['document'],
                    outbox=binding['outbox'])
            except ProtocolBlocked as exc:
                return {'case_id': case_id, 'state': 'COSMOS_OUTCOME_UNKNOWN_NO_AUTO_RETRY',
                        'reason': str(exc), 'cosmos_post_retry_permitted': False}
            return self._reconcile(db, case_id, binding, 'COSMOS_ATTEMPTED')

    def inspect(self, case_id):
        """Nonmutating per-case orphan candidate report. Never proves deletion-safe.

        Real inventory-wide sweeps, retention policy and safe deletion approval
        require the Azure environment and are NOT implemented in T129.
        """
        with self._locked(), self._db() as db:
            binding, state, _ = self._row(db, case_id)
            blob_result = 'NOT_VERIFIED'
            cosmos_result = 'NOT_VERIFIED'
            try:
                self._blob_verify_readonly(binding)
                blob_result = 'CONTENT_VERIFIED'
            except ProtocolBlocked as exc:
                blob_result = str(exc)
            try:
                self._cosmos_verify_readonly(binding)
                cosmos_result = 'PAIR_VERIFIED'
            except ProtocolBlocked as exc:
                cosmos_result = str(exc)
            if blob_result == 'CONTENT_VERIFIED' and cosmos_result == 'PAIR_VERIFIED':
                category = 'CONSISTENT_PAIR'
            elif blob_result == 'CONTENT_VERIFIED' and cosmos_result == 'SAGA_COSMOS_PAIR_NOT_VISIBLE':
                category = 'BLOB_ONLY_ORPHAN_CANDIDATE_NOT_PROVEN'
            else:
                category = 'INCONSISTENT_OR_UNVERIFIED_MANUAL_REVIEW'
            return {'case_id': case_id, 'journal_state': state,
                    'blob_evidence': blob_result, 'cosmos_evidence': cosmos_result,
                    'classification': category, 'deletion_authorized': False,
                    'blob_deletes': 0, 'cosmos_posts': 0}
