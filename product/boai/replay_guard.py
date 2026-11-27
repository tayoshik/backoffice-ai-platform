"""T138 offline-only, durable, fail-closed scan-candidate replay ledger.

The pinned T137 observations are *synthetic*: not Defender-authenticated, not
networked, not release evidence. One host and its local SQLite/lock files only.
No broker settle, DLQ redrive, document modification, or automated promotion.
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
import sqlite3
import stat

from .source_version_gate import CasePin, reconcile_case, _utc

STATES = frozenset(('PREPARED_UNATTESTED', 'RECORDED_UNATTESTED'))
MAX_EVENTS = 100000


class ReplayBlocked(Exception):
    """Fail-closed I/O, corruption, or unsafe local-journal condition."""


class InjectedCrash(Exception):
    """Deterministic test fault AFTER the durable PREPARE transaction."""


def _result(state, reason='', *, active=False):
    return {
        'state': state, 'reason': reason, 'replay_acceptance': active,
        'publisher_attested': False, 'defender_verified_clean': False,
        'document_release_authorized': False, 'document_state': 'PENDING_SCAN',
        'automatic_settlement': False, 'automatic_dlq_redrive': False,
        'azure_environment_verified': False, 'evidence_scope': 'OFFLINE_UNTRUSTED_SINGLE_HOST',
    }


def _hash_pin(pin):
    if not isinstance(pin, CasePin):
        raise ValueError('case pin required')
    return hashlib.sha256(json.dumps(asdict(pin), sort_keys=True,
                                     separators=(',', ':'), ensure_ascii=True).encode()).hexdigest()


def _secure_regular(path):
    if path.is_symlink():
        raise ReplayBlocked('JOURNAL_SYMLINK')
    flags = os.O_RDWR | os.O_CREAT | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_CLOEXEC', 0)
    fd = None
    try:
        fd = os.open(path, flags, 0o600)
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or stat.S_IMODE(st.st_mode) != 0o600:
            raise ReplayBlocked('JOURNAL_UNSAFE_MODE_OR_LINK')
    except OSError:
        raise ReplayBlocked('JOURNAL_OPEN_FAILED') from None
    finally:
        if fd is not None:
            os.close(fd)


class DurableReplayGuard:
    """A single-host offline reference, NOT a distributed lease/attestation."""

    def __init__(self, path):
        p = Path(path)
        if (not p.is_absolute() or not p.parent.is_dir() or p.parent.is_symlink()
                or not p.parent.resolve() == p.parent or not p.name.endswith('.sqlite3')):
            raise ReplayBlocked('JOURNAL_PATH_INVALID')
        self.path = p
        self.lock_path = p.with_name(p.name + '.lock')
        for item in (self.path, self.lock_path):
            _secure_regular(item)
        with self._locked(), self._db() as db:
            db.execute('CREATE TABLE IF NOT EXISTS active ('
                       'document_id TEXT PRIMARY KEY, version_id TEXT NOT NULL, '
                       'pin_hash TEXT NOT NULL, seq INTEGER NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS candidates ('
                       'event_id TEXT PRIMARY KEY, message_id TEXT NOT NULL UNIQUE, '
                       'document_id TEXT NOT NULL, version_id TEXT NOT NULL, '
                       'pin_hash TEXT NOT NULL, payload_hash TEXT NOT NULL, '
                       'state TEXT NOT NULL, seq INTEGER NOT NULL)')
            db.execute('CREATE UNIQUE INDEX IF NOT EXISTS one_candidate_per_version '
                       'ON candidates(document_id, version_id)')

    @contextmanager
    def _locked(self):
        try:
            fd = os.open(self.lock_path, os.O_RDWR | getattr(os, 'O_NOFOLLOW', 0))
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode):
                raise ReplayBlocked('LOCK_UNSAFE')
            if st.st_nlink != 1 or stat.S_IMODE(st.st_mode) != 0o600:
                raise ReplayBlocked('LOCK_UNSAFE')
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise ReplayBlocked('CONCURRENT_RUN_BLOCKED') from None
            yield
        except OSError:
            raise ReplayBlocked('LOCK_UNAVAILABLE') from None
        finally:
            if 'fd' in locals():
                os.close(fd)

    @contextmanager
    def _db(self):
        _secure_regular(self.path)
        try:
            db = sqlite3.connect(str(self.path), timeout=5, isolation_level=None)
            db.execute('PRAGMA journal_mode=DELETE')
            db.execute('PRAGMA synchronous=FULL')
            if db.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise ReplayBlocked('JOURNAL_INTEGRITY_FAILED')
            yield db
        except sqlite3.DatabaseError:
            raise ReplayBlocked('JOURNAL_CORRUPTED_OR_UNAVAILABLE') from None
        finally:
            if 'db' in locals():
                db.close()

    def activate(self, pin):
        """Pin the current document version. Caller-supplied policy is UNTRUSTED."""
        try:
            digest = _hash_pin(pin)
        except (ValueError, TypeError):
            return _result('HOLD_PIN_INVALID')
        with self._locked(), self._db() as db:
            row = db.execute('SELECT version_id,pin_hash,seq FROM active WHERE document_id=?',
                             (pin.document_id,)).fetchone()
            if row is None:
                db.execute('INSERT INTO active VALUES (?,?,?,1)',
                           (pin.document_id, pin.blob_version_id, digest))
                return _result('ACTIVE_VERSION_UNATTESTED')
            if not isinstance(row[2], int) or row[2] < 1 or len(row[1]) != 64:
                raise ReplayBlocked('ACTIVE_ROW_TAMPERED')
            if row[0] == pin.blob_version_id:
                return _result('ACTIVE_ALREADY_PINNED' if row[1] == digest
                               else 'HOLD_PIN_CONFLICT')
            if _utc(pin.blob_version_id) <= _utc(row[0]):
                return _result('HOLD_OLDER_OR_OUT_OF_ORDER_VERSION')
            inflight = db.execute('SELECT 1 FROM candidates WHERE document_id=? AND state=? LIMIT 1',
                                  (pin.document_id, 'PREPARED_UNATTESTED')).fetchone()
            if inflight:
                return _result('HOLD_UNRESOLVED_PREPARE')
            # The previous version remains in the ledger, preserving replay history.
            db.execute('UPDATE active SET version_id=?,pin_hash=?,seq=seq+1 WHERE document_id=?',
                       (pin.blob_version_id, digest, pin.document_id))
            return _result('ACTIVE_VERSION_ADVANCED_UNATTESTED')

    def observe(self, pin, snapshot, *, now, current_quarantine_hcl, fault=None):
        """Record one candidate once; uncertain PREPARE never auto-finishes.

        A status indicating a 'recorded candidate' is not malware clearance,
        not business operation execution, and not Service Bus settlement.
        """
        try:
            digest = _hash_pin(pin)
        except (ValueError, TypeError):
            return _result('HOLD_PIN_INVALID')
        if type(now) not in (int,float) or not math.isfinite(now):
            return _result('HOLD_CLOCK')
        if fault not in (None, 'after_prepare'):
            return _result('HOLD_UNSUPPORTED_FAULT')
        with self._locked(), self._db() as db:
            current = db.execute('SELECT version_id,pin_hash,seq FROM active WHERE document_id=?',
                                 (pin.document_id,)).fetchone()
            if current is None:
                return _result('HOLD_NO_ACTIVE_VERSION')
            if len(current[1]) != 64 or not isinstance(current[2],int) or current[2] < 1:
                raise ReplayBlocked('ACTIVE_ROW_TAMPERED')
            if current[0] != pin.blob_version_id:
                return _result('HOLD_STALE_OR_FUTURE_VERSION')
            if current[1] != digest:
                return _result('HOLD_ACTIVE_PIN_MISMATCH')
            result = reconcile_case(pin, snapshot, now=now,
                                    current_quarantine_hcl=current_quarantine_hcl)
            if result['state'] != 'EVIDENCE_BOUND_UNATTESTED_DESIGN_HOLD':
                return _result('HOLD_T137_EVIDENCE', result['state'])
            payload = snapshot['event_json']
            payload_hash = hashlib.sha256(payload).hexdigest()
            event_id = pin.event_id.lower()
            row = db.execute('SELECT event_id,message_id,document_id,version_id,pin_hash,payload_hash,state '
                             'FROM candidates WHERE event_id=? OR message_id=? OR '
                             '(document_id=? AND version_id=?)',
                             (event_id, pin.message_id,pin.document_id,pin.blob_version_id)).fetchall()
            if len(row) > 1:
                return _result('HOLD_MULTIPLE_CANDIDATES')
            if row:
                old = row[0]
                expected = (event_id,pin.message_id,pin.document_id,
                            pin.blob_version_id,digest,payload_hash)
                if old[:6] != expected:
                    return _result('HOLD_REPLAY_ID_OR_PAYLOAD_CONFLICT')
                if old[6] == 'PREPARED_UNATTESTED':
                    return _result('HOLD_UNCERTAIN_PREPARE_NO_RETRY')
                if old[6] == 'RECORDED_UNATTESTED':
                    return _result('DUPLICATE_ALREADY_RECORDED_NO_REPROCESS')
                raise ReplayBlocked('CANDIDATE_STATE_TAMPERED')
            cnt = db.execute('SELECT COUNT(*) FROM candidates').fetchone()[0]
            if cnt >= MAX_EVENTS:
                return _result('HOLD_LEDGER_CAPACITY')
            try:
                db.execute('BEGIN IMMEDIATE')
                db.execute('INSERT INTO candidates VALUES (?,?,?,?,?,?,?,1)',
                           (event_id,pin.message_id,pin.document_id,pin.blob_version_id,
                            digest,payload_hash,'PREPARED_UNATTESTED'))
                db.commit()
            except sqlite3.DatabaseError:
                db.rollback()
                raise ReplayBlocked('PREPARE_PERSIST_FAILED') from None
            if fault == 'after_prepare':
                raise InjectedCrash('after durable PREPARE; manual review is mandatory')
            db.execute('BEGIN IMMEDIATE')
            changed=db.execute('UPDATE candidates SET state=?,seq=seq+1 WHERE event_id=? '
                               'AND state=? AND seq=1',
                               ('RECORDED_UNATTESTED',event_id,'PREPARED_UNATTESTED'))
            if changed.rowcount != 1:
                db.rollback()
                raise ReplayBlocked('RECORDED_CAS_FAILED')
            db.commit()
            return _result('CANDIDATE_RECORDED_UNATTESTED', active=True)

    def status(self, document_id):
        if not isinstance(document_id,str) or not 1 <= len(document_id) <= 127:
            return _result('HOLD_DOCUMENT_ID')
        with self._locked(), self._db() as db:
            a=db.execute('SELECT version_id,pin_hash,seq FROM active WHERE document_id=?',
                         (document_id,)).fetchone()
            if a is None:
                return _result('NOT_REGISTERED')
            if len(a[1]) != 64 or not isinstance(a[2], int) or a[2] < 1:
                raise ReplayBlocked('ACTIVE_ROW_TAMPERED')
            events=db.execute('SELECT state,seq,event_id FROM candidates WHERE document_id=?',
                              (document_id,)).fetchall()
            if any(s not in STATES or rev not in (1,2) or (s=='PREPARED_UNATTESTED') != (rev==1)
                   for s,rev,_ in events):
                raise ReplayBlocked('JOURNAL_STATE_TAMPERED')
            if any(s == 'PREPARED_UNATTESTED' for s,_,_ in events):
                return _result('HOLD_UNCERTAIN_PREPARE_NO_RETRY')
            return _result('ACTIVE_WITH_RECORDED_CANDIDATES_UNATTESTED' if events else 'ACTIVE_NO_EVIDENCE')
