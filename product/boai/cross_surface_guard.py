"""T142 synthetic cross-surface authorization consistency and ACL revocation.

This is an OFFLINE policy simulator, not a trusted authorization gateway.
No Entra credentials, genuine Defender attestation, production authorization,
T118 Web/API/Worker integration or business effect execution is performed.
All inspection outcomes deny access, including matched provisional policy.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import math
import os
from pathlib import Path
import re
import secrets
import sqlite3
import stat

from . import provisional_classification as draft

SURFACE_ACTIONS = {
    'WEB': ('VIEW_METADATA','READ_CONTENT','UPLOAD','DELETE','MANAGE_ACL','DOWNLOAD'),
    'API': draft.OPERATIONS,
    'WORKER': ('READ_CONTENT','SUMMARIZE','VIEW_TAGS','EDIT_TAGS'),
    'SEARCH': ('SEARCH','VIEW_METADATA'),
    'SUMMARY': ('SUMMARIZE','READ_CONTENT'),
    'TAG': ('VIEW_TAGS','EDIT_TAGS'),
    'DELETE': ('DELETE',),
    'DOWNLOAD': ('DOWNLOAD',),
}
MAX_TICKET_AGE = 300
_NONCE = re.compile(r'[0-9a-f]{32}\Z')


def _reply(state, reason='', *, surface='NONE', action='NONE', draft_match=False):
    return {
        'state': state, 'reason': reason[:120],
        'surface': surface, 'action': action,
        'provisional_policy_match': draft_match,
        'authorization_granted': False, 'business_policy_approved': False,
        'classification_canonical': False, 'document_release_authorized': False,
        'search_index_authorized': False, 'summarization_authorized': False,
        'tags_write_authorized': False, 'delete_authorized': False,
        'broker_settlement_authorized': False, 'download_authorized': False,
        'publisher_attested': False, 'defender_verified_clean': False,
        'document_state': 'PENDING_SCAN', 'release': 'NO_GO',
        'evidence_scope': 'OFFLINE_SYNTHETIC_ACL_SIMULATOR',
        't118_enforcement_integrated': False,
    }


def _clock(t):
    return type(t) in (int, float) and math.isfinite(t) and 0 <= t <= 1e12


@dataclass(frozen=True)
class OfflineTicket:
    nonce: str
    actor_id: str
    doc_id: str
    actor_epoch: int
    acl_epoch: int
    document_version: int
    policy_generation: int
    issued_at: int
    expires_at: int


def _check_file(path):
    if not path.is_absolute() or not path.parent.is_dir() or path.parent.is_symlink():
        raise ValueError('unsafe local simulator directory')
    if path.exists() or path.is_symlink():
        st = path.lstat()
        if (not stat.S_ISREG(st.st_mode) or stat.S_IMODE(st.st_mode) != 0o600
                or st.st_nlink != 1 or st.st_uid != os.getuid()):
            raise ValueError('unsafe local simulator file')
    else:
        fd = os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os,'O_NOFOLLOW',0), 0o600)
        os.close(fd)


class OfflineCrossSurfaceGuard:
    """Local SQLite-backed *synthetic* policy reference; never an access grant.

    A review holds a SQLite BEGIN IMMEDIATE transaction across its *read-only*
    policy decision. It cannot be used for a real effect because the transaction
    ends before control returns, and no effect is ever invoked by this class.
    """

    def __init__(self, path=None):
        self.path = None if path is None else Path(path)
        if self.path is not None:
            _check_file(self.path)
        self.db = sqlite3.connect(':memory:' if self.path is None else str(self.path),
                                  isolation_level=None, timeout=4, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute('PRAGMA foreign_keys=ON')
        self.db.execute('PRAGMA busy_timeout=4000')
        self.db.execute('PRAGMA synchronous=FULL')
        if self.path is not None:
            self.db.execute('PRAGMA journal_mode=DELETE')
        self.db.executescript('''
          CREATE TABLE IF NOT EXISTS actors(
            actor_id TEXT PRIMARY KEY, department INTEGER NOT NULL, role TEXT NOT NULL,
            active INTEGER NOT NULL CHECK(active IN (0,1)), epoch INTEGER NOT NULL);
          CREATE TABLE IF NOT EXISTS documents(
            doc_id TEXT PRIMARY KEY, department INTEGER NOT NULL, owner TEXT NOT NULL,
            classification TEXT NOT NULL, source_state TEXT NOT NULL,
            version INTEGER NOT NULL, acl_epoch INTEGER NOT NULL,
            retired INTEGER NOT NULL CHECK(retired IN (0,1)) DEFAULT 0);
          CREATE TABLE IF NOT EXISTS acl(
            doc_id TEXT NOT NULL REFERENCES documents(doc_id), actor_id TEXT NOT NULL REFERENCES actors(actor_id),
            operation TEXT NOT NULL, PRIMARY KEY(doc_id,actor_id,operation));
          CREATE TABLE IF NOT EXISTS sessions(
            nonce TEXT PRIMARY KEY, actor_id TEXT NOT NULL, doc_id TEXT NOT NULL,
            actor_epoch INTEGER NOT NULL, acl_epoch INTEGER NOT NULL,
            document_version INTEGER NOT NULL, policy_generation INTEGER NOT NULL,
            issued_at INTEGER NOT NULL, expires_at INTEGER NOT NULL);
          CREATE TABLE IF NOT EXISTS policy(
            id INTEGER PRIMARY KEY CHECK(id=1), generation INTEGER NOT NULL);
          INSERT OR IGNORE INTO policy(id,generation) VALUES(1,1);
        ''')
        with self._tx():
            for i in range(1,43):
                dept, role = draft.actor_slot(f'ACT-{i:02d}')
                self.db.execute('INSERT OR IGNORE INTO actors VALUES(?,?,?,?,?)',
                                (f'ACT-{i:02d}', dept, role, 1, 1))

    def close(self):
        self.db.close()

    @contextmanager
    def _tx(self):
        self.db.execute('BEGIN IMMEDIATE')
        try:
            yield
        except BaseException:
            self.db.rollback()
            raise
        else:
            self.db.commit()

    def _actor(self, actor_id):
        if draft.actor_slot(actor_id) is None:
            return None
        row = self.db.execute('SELECT * FROM actors WHERE actor_id=?',(actor_id,)).fetchone()
        if row is None:
            return None
        item = dict(row)
        return draft.Actor(item['actor_id'],item['department'],item['role'],
                           bool(item['active']),draft.SYNTHETIC_IDENTITY,item['epoch'])

    def _doc(self, doc_id):
        row=self.db.execute('SELECT * FROM documents WHERE doc_id=?',(doc_id,)).fetchone()
        if row is None:
            return None, False
        grants=tuple((x[0],x[1]) for x in self.db.execute(
            'SELECT actor_id,operation FROM acl WHERE doc_id=? ORDER BY actor_id,operation',(doc_id,)))
        item=dict(row)
        return draft.Document(item['doc_id'],item['department'],item['owner'],
                              item['classification'],item['source_state'],item['version'],
                              item['acl_epoch'],grants),bool(item['retired'])

    def install_test_document(self, doc):
        """Load *metadata only* fixture, never a real document or T118 row."""
        if not draft._valid_doc(doc) or doc.version != 1 or doc.acl_epoch != 1:
            raise ValueError('unapproved or invalid synthetic document')
        with self._tx():
            self.db.execute('INSERT INTO documents VALUES(?,?,?,?,?,?,?,0)',
                (doc.doc_id,doc.department,doc.owner,doc.classification,
                 doc.source_state,doc.version,doc.acl_epoch))
            for actor_id,op in doc.grants:
                self.db.execute('INSERT INTO acl VALUES(?,?,?)',(doc.doc_id,actor_id,op))

    def issue_offline_ticket(self, actor_id, doc_id, *, now):
        """A DB-bound random fixture token; NOT authentication of a human user."""
        if not _clock(now):
            raise ValueError('invalid simulated clock')
        now=int(now)
        with self._tx():
            actor=self._actor(actor_id)
            doc,retired=self._doc(doc_id)
            if (actor is None or doc is None or retired or not actor.active
                or actor.department != doc.department):
                raise ValueError('unavailable synthetic actor or document')
            generation=self.db.execute('SELECT generation FROM policy WHERE id=1').fetchone()[0]
            item=OfflineTicket(secrets.token_hex(16),actor_id,doc_id,actor.epoch,
                               doc.acl_epoch,doc.version,generation,now,now+MAX_TICKET_AGE)
            self.db.execute('INSERT INTO sessions VALUES(?,?,?,?,?,?,?,?,?)',
                tuple(getattr(item,key) for key in OfflineTicket.__dataclass_fields__))
            return item

    def review(self, ticket, surface, operation, *, now, alleged_permission=None):
        """A positive draft match still has authorization_granted=False."""
        if not isinstance(surface,str) or surface not in SURFACE_ACTIONS:
            return _reply('HOLD_UNKNOWN_SURFACE')
        if not isinstance(operation,str) or operation not in SURFACE_ACTIONS[surface]:
            return _reply('HOLD_SURFACE_OPERATION_MISMATCH',surface=surface)
        if alleged_permission is not None:
            return _reply('HOLD_ALLEGED_PERMISSION',surface=surface,action=operation)
        if not isinstance(ticket,OfflineTicket) or not _clock(now):
            return _reply('HOLD_TICKET_OR_CLOCK',surface=surface,action=operation)
        if (not isinstance(ticket.nonce,str) or not _NONCE.fullmatch(ticket.nonce)
            or any(type(getattr(ticket,k)) is not int for k in (
                'actor_epoch','acl_epoch','document_version','policy_generation','issued_at','expires_at'))
            or ticket.expires_at-ticket.issued_at != MAX_TICKET_AGE
            or now < ticket.issued_at or now >= ticket.expires_at):
            return _reply('HOLD_EXPIRED_OR_FORGED_TICKET',surface=surface,action=operation)
        try:
            with self._tx():
                row=self.db.execute('SELECT * FROM sessions WHERE nonce=?',(ticket.nonce,)).fetchone()
                if row is None or any(row[key] != getattr(ticket,key) for key in OfflineTicket.__dataclass_fields__):
                    return _reply('HOLD_SESSION_BINDING',surface=surface,action=operation)
                actor=self._actor(ticket.actor_id)
                doc,retired=self._doc(ticket.doc_id)
                generation=self.db.execute('SELECT generation FROM policy WHERE id=1').fetchone()[0]
                if actor is None or doc is None or retired or not actor.active:
                    return _reply('HOLD_REVOKED_IDENTITY_OR_DOCUMENT',surface=surface,action=operation)
                if (actor.department!=doc.department or actor.epoch!=ticket.actor_epoch
                    or doc.version!=ticket.document_version or doc.acl_epoch!=ticket.acl_epoch
                    or generation!=ticket.policy_generation):
                    return _reply('HOLD_STALE_ACL_OR_POLICY',surface=surface,action=operation)
                ctx=draft.DecisionContext(policy_revision=1,document_version=doc.version,
                                          acl_epoch=doc.acl_epoch,actor_epoch=actor.epoch)
                d=draft.decide(actor,doc,operation,context=ctx)
                if d.get('authorization_granted') is not False or d.get('business_policy_approved') is not False:
                    return _reply('HOLD_ESCALATED_DRAFT_CLAIM',surface=surface,action=operation)
                if d['state']=='POLICY_MATCH_DRAFT_ONLY':
                    return _reply('DRAFT_MATCH_DENIED',surface=surface,action=operation,draft_match=True)
                return _reply('HOLD_DRAFT_'+d['state'],surface=surface,action=operation)
        except (sqlite3.DatabaseError, ValueError, TypeError, KeyError, AttributeError):
            return _reply('HOLD_LOCAL_POLICY_UNAVAILABLE',surface=surface,action=operation)

    def attempt_effect(self, ticket, surface, operation, executor, *, now,
                       alleged_permission=None):
        """No user-supplied executor is ever run. Never use this in production."""
        if not callable(executor):
            return _reply('HOLD_EXECUTOR_NOT_CALLABLE')
        return self.review(ticket,surface,operation,now=now,
                           alleged_permission=alleged_permission)

    def simulate_acl_change(self, manager_id, doc_id, grantee_id, operation, *, grant):
        """Atomic synthetic change increments ACL epoch, invalidating old tickets."""
        if type(grant) is not bool or operation not in draft.READ_PERMISSIONS:
            raise ValueError('invalid simulated ACL action')
        with self._tx():
            manager=self._actor(manager_id)
            doc,retired=self._doc(doc_id)
            grantee=self._actor(grantee_id)
            if (manager is None or doc is None or grantee is None or retired
                or not manager.active or manager.role!='DEPARTMENT_MANAGER'
                or manager.department!=doc.department or grantee.department!=doc.department
                or grantee_id==doc.owner and not grant):
                raise ValueError('manager, owner or department mismatch')
            old=self.db.execute('SELECT 1 FROM acl WHERE doc_id=? AND actor_id=? AND operation=?',
                                (doc_id,grantee_id,operation)).fetchone()
            if bool(old)==grant:
                raise ValueError('no synthetic ACL state change')
            if grant:
                self.db.execute('INSERT INTO acl VALUES(?,?,?)',(doc_id,grantee_id,operation))
            else:
                self.db.execute('DELETE FROM acl WHERE doc_id=? AND actor_id=? AND operation=?',
                                (doc_id,grantee_id,operation))
            self.db.execute('UPDATE documents SET acl_epoch=acl_epoch+1 WHERE doc_id=?',(doc_id,))

    def simulate_disable_actor(self, actor_id):
        with self._tx():
            actor=self._actor(actor_id)
            if actor is None or not actor.active:
                raise ValueError('not an active synthetic actor')
            self.db.execute('UPDATE actors SET active=0, epoch=epoch+1 WHERE actor_id=?',(actor_id,))

    def simulate_actor_epoch_change(self, actor_id):
        with self._tx():
            if self._actor(actor_id) is None:
                raise ValueError('invalid synthetic actor')
            self.db.execute('UPDATE actors SET epoch=epoch+1 WHERE actor_id=?',(actor_id,))

    def simulate_classification_change(self, manager_id, doc_id, classification):
        if classification not in draft.DRAFT_LEVELS:
            raise ValueError('unapproved classification')
        with self._tx():
            actor=self._actor(manager_id)
            doc,retired=self._doc(doc_id)
            if (actor is None or doc is None or retired or not actor.active
                or actor.role!='DEPARTMENT_MANAGER' or actor.department!=doc.department
                or doc.classification==classification):
                raise ValueError('unauthorized simulation change')
            self.db.execute('UPDATE documents SET classification=?,version=version+1,acl_epoch=acl_epoch+1 WHERE doc_id=?',
                            (classification,doc_id))

    def simulate_policy_rotation(self):
        with self._tx():
            self.db.execute('UPDATE policy SET generation=generation+1 WHERE id=1')

    def simulate_retire_document(self,manager_id,doc_id):
        with self._tx():
            actor=self._actor(manager_id)
            doc,retired=self._doc(doc_id)
            if (actor is None or doc is None or retired or not actor.active
                or actor.role!='DEPARTMENT_MANAGER' or actor.department!=doc.department):
                raise ValueError('unauthorized retirement simulation')
            self.db.execute('UPDATE documents SET retired=1,version=version+1,acl_epoch=acl_epoch+1 WHERE doc_id=?',
                            (doc_id,))


def inspect_t118_classification_gap(db):
    """Inspect a local T118 SQLite schema only; no release or approvals."""
    try:
        columns=tuple(x[1] for x in db.execute('PRAGMA table_info(documents)').fetchall())
        result=draft.audit_t118_schema(columns)
    except (sqlite3.DatabaseError,TypeError,AttributeError):
        return _reply('HOLD_T118_SCHEMA_UNAVAILABLE')
    return _reply(result['state'],result['reason'])
