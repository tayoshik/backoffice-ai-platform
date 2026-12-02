"""T145 offline read-only-effect publication CAS: every protected effect DENIED.

This is a single-host SQLite reference that durably records HELD intents using
compare-and-swap. It never authenticates Microsoft Defender, approves a document,
starts a summary, writes search indexes, copies Blobs, settles messages, or
invokes the supplied executor. A verified SHA chain is not a signed attestation.
"""
from __future__ import annotations

from dataclasses import asdict
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3

from .source_version_gate import CasePin

ACTIONS = frozenset({
    'PUBLISH', 'SEARCH_INDEX', 'SUMMARIZE', 'COPY_PROCESSED',
    'DOWNLOAD', 'BROKER_COMPLETE', 'MARK_SCAN_CLEAN', 'TAG_WRITE',
})
_KEY = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{1,79}\Z')
_SHA = re.compile(r'[0-9a-f]{64}\Z')


def _canonical(x):
    return json.dumps(x, sort_keys=True, ensure_ascii=True,
                      separators=(',', ':'), allow_nan=False)


def _fingerprint(pin):
    return hashlib.sha256(_canonical(asdict(pin)).encode('ascii')).hexdigest()


def _held(state, reason='', *, rev=None, attempt_count=None):
    return {
        'state': state, 'reason': reason[:100], 'cas_revision': rev,
        'held_attempts': attempt_count, 'authorization_granted': False,
        'publisher_attested': False, 'defender_verified_clean': False,
        'document_release_authorized': False, 'search_index_authorized': False,
        'summarization_authorized': False, 'download_authorized': False,
        'broker_settlement_authorized': False, 'automatic_dlq_redrive': False,
        'document_state': 'PENDING_SCAN', 'release': 'NO_GO',
        'azure_environment_verified': False, 'formal_st': '0/20',
        'evidence_scope': 'T145_OFFLINE_UNATTESTED_CAS',
    }


def _positive(value):
    return type(value) is int and value > 0


def _path(path):
    p = Path(path)
    if not p.is_absolute():
        raise ValueError('absolute path required')
    if p.is_symlink() or (p.exists() and (not p.is_file() or p.stat().st_nlink != 1)):
        raise ValueError('unsafe SQLite path')
    # The test/WSL root must already exist, never silently create directories.
    if not p.parent.is_dir() or p.parent.is_symlink():
        raise ValueError('unsafe SQLite directory')
    return p


class InjectedCrash(RuntimeError):
    """Simulate crash before or after a durable held intent commit."""


class OfflinePublishCASGate:
    """Durable deny-only CAS for a *synthetic* CasePin, not a publisher gate.

    A matching T143 mock observation cannot authorize real-world side effects.
    SQLite transactions serialize local concurrent writers; a distributed
    store, authenticated actor, and external receipt anchor remain unimplemented.
    """

    def __init__(self, db_path):
        self.path = _path(db_path)
        # Create the database inode at 0600 before SQLite can write sensitive
        # metadata; the WSL runner also sets umask 077.
        if not self.path.exists():
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
                os.close(fd)
            except FileExistsError:
                pass  # A concurrent initializer must pass _path/_tx checks.
        with self._tx() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS cases(
                  case_id TEXT PRIMARY KEY, identity_sha TEXT NOT NULL,
                  blob_version TEXT NOT NULL, content_sha TEXT NOT NULL,
                  receipt_head TEXT NOT NULL, policy_epoch INTEGER NOT NULL,
                  acl_epoch INTEGER NOT NULL, revision INTEGER NOT NULL,
                  state TEXT NOT NULL CHECK(state='BLOCKED'));
                CREATE TABLE IF NOT EXISTS attempts(
                  case_id TEXT NOT NULL, request_id TEXT NOT NULL,
                  action TEXT NOT NULL, identity_sha TEXT NOT NULL,
                  before_rev INTEGER NOT NULL, after_rev INTEGER NOT NULL,
                  reason TEXT NOT NULL, PRIMARY KEY(case_id, request_id),
                  FOREIGN KEY(case_id) REFERENCES cases(case_id));
            ''')
        os.chmod(self.path,0o600)

    @contextmanager
    def _tx(self):
        _path(self.path)
        if self.path.exists() and self.path.stat().st_mode & 0o077:
            raise ValueError('SQLite journal permissions too broad')
        db = sqlite3.connect(self.path, timeout=8, isolation_level=None)
        try:
            db.execute('PRAGMA foreign_keys=ON')
            db.execute('PRAGMA busy_timeout=8000')
            db.execute('PRAGMA synchronous=FULL')
            db.execute('BEGIN IMMEDIATE')
            if db.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                raise ValueError('corrupt SQLite journal')
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def register(self, pin, *, receipt_head, policy_epoch, acl_epoch):
        if not isinstance(pin,CasePin) or not isinstance(receipt_head,str) or not _SHA.fullmatch(receipt_head):
            return _held('HOLD_PIN_OR_ANCHOR')
        if not _positive(policy_epoch) or not _positive(acl_epoch):
            return _held('HOLD_POLICY_EPOCH')
        fingerprint = _fingerprint(pin)
        with self._tx() as db:
            row=db.execute('SELECT identity_sha,blob_version,content_sha,receipt_head,policy_epoch,acl_epoch,revision FROM cases WHERE case_id=?', (pin.dispatch_case_id,)).fetchone()
            if row is not None:
                expected=(fingerprint,pin.blob_version_id,pin.source_sha256,receipt_head,policy_epoch,acl_epoch)
                if tuple(row[:6])!=expected:
                    return _held('HOLD_CASE_PIN_CONFLICT', rev=row[6])
                return _held('HOLD_ALREADY_PINNED', rev=row[6])
            db.execute('INSERT INTO cases VALUES(?,?,?,?,?,?,?,?,?)',
                       (pin.dispatch_case_id,fingerprint,pin.blob_version_id,
                        pin.source_sha256,receipt_head,policy_epoch,acl_epoch,1,'BLOCKED'))
            return _held('HOLD_REGISTERED_UNATTESTED', rev=1)

    def rotate_acl(self, pin, *, expected_revision, next_acl_epoch):
        """Purely synthetic stale-epoch fencing; NEVER an identity approval."""
        if not isinstance(pin,CasePin) or not _positive(expected_revision) or not _positive(next_acl_epoch):
            return _held('HOLD_ROTATION_INVALID')
        with self._tx() as db:
            row=db.execute('SELECT identity_sha,revision,acl_epoch FROM cases WHERE case_id=?',
                           (pin.dispatch_case_id,)).fetchone()
            if row is None or row[0]!=_fingerprint(pin):return _held('HOLD_CASE_PIN_CONFLICT')
            if row[1]!=expected_revision:return _held('HOLD_CAS_CONFLICT',rev=row[1])
            if next_acl_epoch<=row[2]:return _held('HOLD_ACL_EPOCH_NON_MONOTONIC',rev=row[1])
            changed=db.execute('UPDATE cases SET revision=revision+1,acl_epoch=? WHERE case_id=? AND revision=?',
                               (next_acl_epoch,pin.dispatch_case_id,expected_revision)).rowcount
            if changed!=1:return _held('HOLD_CAS_CONFLICT',rev=row[1])
            return _held('HOLD_ACL_ROTATED',rev=row[1]+1)

    def attempt(self, action, pin, request_id, *, expected_revision,
                receipt_head, policy_epoch, acl_epoch, observation=None,
                executor=None, fault=None):
        """Records a denied candidate once, and NEVER invokes ``executor``.

        ``observation`` is a caller-supplied T143/T140 candidate only; a
        plausible dict is not proof of publisher authenticity or authorization.
        """
        if not isinstance(action, str) or action not in ACTIONS:return _held('HOLD_ACTION_UNKNOWN')
        if not isinstance(pin, CasePin):return _held('HOLD_PIN_MISSING')
        if not isinstance(request_id,str) or not _KEY.fullmatch(request_id):
            return _held('HOLD_REQUEST_INVALID')
        if not (_positive(expected_revision) and _positive(acl_epoch) and _positive(policy_epoch)):
            return _held('HOLD_CONTEXT_INVALID')
        if not isinstance(receipt_head,str) or not _SHA.fullmatch(receipt_head):
            return _held('HOLD_ANCHOR_INVALID')
        if fault not in (None,'before_commit','after_commit'):
            return _held('HOLD_FAULT_UNKNOWN')
        # Not even a callable malicious executor is needed for DENY.
        digest = _fingerprint(pin)
        with self._tx() as db:
            row=db.execute('SELECT identity_sha,blob_version,content_sha,receipt_head,policy_epoch,acl_epoch,revision FROM cases WHERE case_id=?',
                           (pin.dispatch_case_id,)).fetchone()
            if row is None:return _held('HOLD_CASE_NOT_REGISTERED')
            if row[0]!=digest or row[1]!=pin.blob_version_id or row[2]!=pin.source_sha256:
                return _held('HOLD_SOURCE_VERSION_CHANGED',rev=row[6])
            if row[3]!=receipt_head or row[4]!=policy_epoch or row[5]!=acl_epoch:
                return _held('HOLD_POLICY_OR_RECEIPT_CHANGED',rev=row[6])
            old=db.execute('SELECT action,identity_sha,after_rev FROM attempts WHERE case_id=? AND request_id=?',
                           (pin.dispatch_case_id,request_id)).fetchone()
            if old is not None:
                if old[0]!=action or old[1]!=digest:return _held('HOLD_REQUEST_REUSE_CONFLICT',rev=row[6])
                return _held('HOLD_DUPLICATE_NO_EFFECT',rev=row[6],attempt_count=self._count(db,pin.dispatch_case_id))
            if row[6]!=expected_revision:return _held('HOLD_CAS_CONFLICT',rev=row[6])
            if observation is not None and (not isinstance(observation,dict) or
                observation.get('document_release_authorized') is not False or
                observation.get('publisher_attested') is not False or
                observation.get('authorization_granted') is not False or
                observation.get('release') != 'NO_GO'):
                reason='HOLD_FORGED_OR_UNTRUSTED_OBSERVATION'
            elif observation is None:
                reason='HOLD_NO_EVIDENCE'
            else:
                reason='HOLD_T143_UNATTESTED_UNWIRED'
            db.execute('INSERT INTO attempts VALUES(?,?,?,?,?,?,?)',
                       (pin.dispatch_case_id,request_id,action,digest,row[6],row[6]+1,reason))
            updated=db.execute('UPDATE cases SET revision=revision+1 WHERE case_id=? AND revision=? AND state=\'BLOCKED\'',
                               (pin.dispatch_case_id,expected_revision)).rowcount
            if updated!=1:raise ValueError('internal CAS update invariant')
            if fault=='before_commit':raise InjectedCrash('BEFORE_COMMIT_NO_EFFECT')
            response=_held(reason,rev=row[6]+1,attempt_count=self._count(db,pin.dispatch_case_id))
        if fault=='after_commit':raise InjectedCrash('AFTER_COMMIT_UNCERTAIN_NO_EFFECT')
        return response

    @staticmethod
    def _count(db, case_id):
        return db.execute('SELECT count(*) FROM attempts WHERE case_id=?', (case_id,)).fetchone()[0]

    def inspect(self, pin):
        if not isinstance(pin,CasePin):return _held('HOLD_PIN_MISSING')
        with self._tx() as db:
            row=db.execute('SELECT identity_sha,revision,state FROM cases WHERE case_id=?',
                           (pin.dispatch_case_id,)).fetchone()
            if row is None:return _held('HOLD_CASE_NOT_REGISTERED')
            if row[0]!=_fingerprint(pin) or row[2]!='BLOCKED':
                return _held('HOLD_CASE_PIN_CONFLICT')
            return _held('HOLD_INSPECT_BLOCKED',rev=row[1],attempt_count=self._count(db,pin.dispatch_case_id))