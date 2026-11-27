"""T150: metadata-only, deny-only cross-surface cache invalidation reference.

This is a local SQLite synthetic consistency experiment: not T118 Web/API/
Worker enforcement, Entra, actual authentication, Defender attestation, Search,
LLM, Redis or distributed cache invalidation. It NEVER grants real effects.

Every cache read rechecks the *current* actor, document, ACL and global policy
revisions from SQLite within BEGIN IMMEDIATE. Revocations and deletions of
cached receipts commit atomically with the version change and an event log.
The all-deny behavior is intentional even for provisional policy matches.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import hmac
import os
from pathlib import Path
import re
import secrets
import sqlite3
import stat

from . import provisional_classification as draft
from .cross_surface_guard import SURFACE_ACTIONS

_HEX64 = re.compile(r'[0-9a-f]{64}\Z')
_HEX32 = re.compile(r'[0-9a-f]{32}\Z')
TTL = 300


def _out(state, *, surface=None, operation=None, match=False,
         invalidated=0, sequence=None, reason=''):
    return {
        'state': state, 'surface':surface, 'operation':operation,
        'provisional_policy_match':match,
        'invalidated_cache_entries':invalidated,
        'invalidation_sequence':sequence,
        'reason':reason[:80],
        'authorization_granted':False, 'business_policy_approved':False,
        'defender_verified_clean':False, 'publisher_attested':False,
        'document_release_authorized':False, 'search_index_authorized':False,
        'summarization_authorized':False, 'tags_write_authorized':False,
        'delete_authorized':False, 'download_authorized':False,
        'broker_settlement_authorized':False,
        'cache_approval_proven':False, 'live_sut_integrated':False,
        'actor_identity_real':False, 'azure_environment_verified':False,
        'document_state':'PENDING_SCAN', 'formal_st':'0/20',
        'release':'NO_GO', 'scope':'T150_LOCAL_METADATA_CACHE_SIMULATOR',
    }


def _good_time(now):
    return type(now) is int and 0 <= now <= 10_000_000_000


def _path(path):
    if not isinstance(path,(str,Path)):
        raise ValueError('file path must be supplied')
    p=Path(path)
    if (not p.is_absolute() or not p.parent.is_dir()
            or p.parent.is_symlink() or p.name in ('','.','..')):
        raise ValueError('unsafe path')
    if not p.exists() and not p.is_symlink():
        try:
            fd=os.open(p,os.O_CREAT|os.O_EXCL|os.O_WRONLY|getattr(os,'O_NOFOLLOW',0),0o600)
            os.close(fd)
        except FileExistsError:
            pass
    st=p.lstat()
    if (not stat.S_ISREG(st.st_mode) or st.st_nlink != 1
            or st.st_uid != os.getuid() or stat.S_IMODE(st.st_mode)!=0o600):
        raise ValueError('local DB must be owned regular 0600 file')
    return p


@dataclass(frozen=True)
class CacheReceipt:
    nonce: str
    actor_id: str
    doc_id: str
    surface: str
    operation: str
    source_sha256: str
    actor_epoch: int
    doc_version: int
    acl_epoch: int
    policy_epoch: int
    issued_at: int
    expires_at: int


class OfflineCacheInvalidator:
    """One-host synthetic cache with deny-only effects and durable tombstones."""

    def __init__(self,path):
        self.path=_path(path)
        with self._tx() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS actors (
                  actor_id TEXT PRIMARY KEY, department INTEGER NOT NULL,
                  epoch INTEGER NOT NULL, active INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS docs (
                  doc_id TEXT PRIMARY KEY, department INTEGER NOT NULL,
                  owner TEXT NOT NULL, classification TEXT NOT NULL,
                  source_sha TEXT NOT NULL, version INTEGER NOT NULL,
                  acl_epoch INTEGER NOT NULL, retired INTEGER NOT NULL DEFAULT 0);
                CREATE TABLE IF NOT EXISTS grants (
                  doc_id TEXT NOT NULL, actor_id TEXT NOT NULL,
                  operation TEXT NOT NULL,
                  PRIMARY KEY(doc_id,actor_id,operation),
                  FOREIGN KEY(doc_id) REFERENCES docs(doc_id));
                CREATE TABLE IF NOT EXISTS policy (
                  id INTEGER PRIMARY KEY CHECK(id=1), epoch INTEGER NOT NULL,
                  business_approved INTEGER NOT NULL DEFAULT 0);
                CREATE TABLE IF NOT EXISTS receipts (
                  nonce TEXT PRIMARY KEY, actor_id TEXT NOT NULL,
                  doc_id TEXT NOT NULL, surface TEXT NOT NULL,
                  operation TEXT NOT NULL, source_sha256 TEXT NOT NULL,
                  actor_epoch INTEGER NOT NULL, doc_version INTEGER NOT NULL,
                  acl_epoch INTEGER NOT NULL, policy_epoch INTEGER NOT NULL,
                  issued_at INTEGER NOT NULL, expires_at INTEGER NOT NULL);
                CREATE INDEX IF NOT EXISTS ix_receipts_doc ON receipts(doc_id);
                CREATE INDEX IF NOT EXISTS ix_receipts_actor ON receipts(actor_id);
                CREATE TABLE IF NOT EXISTS invalidations (
                  seq INTEGER PRIMARY KEY AUTOINCREMENT,
                  kind TEXT NOT NULL, doc_id TEXT, actor_id TEXT,
                  invalidated INTEGER NOT NULL, policy_epoch INTEGER NOT NULL);
            ''')
            db.execute('INSERT OR IGNORE INTO policy(id,epoch,business_approved) VALUES(1,1,0)')
            for index in range(1,43):
                db.execute('INSERT OR IGNORE INTO actors VALUES(?,?,1,1)',
                           (f'ACT-{index:02d}',draft.actor_slot(f'ACT-{index:02d}')[0]))
            # Changing roster meaning or policy approval in the DB is an
            # integrity violation. No auto migration or implicit approval.
            row=db.execute('SELECT * FROM policy WHERE id=1').fetchone()
            if row['business_approved']!=0 or row['epoch']<1:
                raise ValueError('untrusted synthetic policy metadata')
            actors=db.execute('SELECT actor_id,department FROM actors').fetchall()
            if (len(actors)!=42 or any(draft.actor_slot(r['actor_id']) is None or
                  draft.actor_slot(r['actor_id'])[0]!=r['department'] for r in actors)):
                raise ValueError('roster drift')

    @contextmanager
    def _tx(self):
        _path(self.path)
        db=sqlite3.connect(str(self.path),isolation_level=None,timeout=5)
        db.row_factory=sqlite3.Row
        try:
            db.execute('PRAGMA busy_timeout=5000')
            db.execute('PRAGMA foreign_keys=ON')
            db.execute('PRAGMA trusted_schema=OFF')
            db.execute('PRAGMA synchronous=FULL')
            db.execute('BEGIN IMMEDIATE')
            try:
                yield db
                db.commit()
            except BaseException:
                db.rollback()
                raise
        finally:
            db.close()

    @staticmethod
    def _policy_epoch(db):
        row=db.execute('SELECT epoch,business_approved FROM policy WHERE id=1').fetchone()
        if row is None or row['business_approved']!=0 or type(row['epoch']) is not int or row['epoch']<1:
            raise ValueError('invalid policy')
        return row['epoch']

    @staticmethod
    def _actor(db, actor_id):
        if draft.actor_slot(actor_id) is None:
            return None
        return db.execute('SELECT * FROM actors WHERE actor_id=?',(actor_id,)).fetchone()

    @staticmethod
    def _doc(db,doc_id):
        if not isinstance(doc_id,str):
            return None
        return db.execute('SELECT * FROM docs WHERE doc_id=?',(doc_id,)).fetchone()

    @staticmethod
    def _manager(db,actor_id,doc):
        row=OfflineCacheInvalidator._actor(db,actor_id)
        slot=draft.actor_slot(actor_id)
        return (row is not None and row['active']==1 and slot is not None
                and slot[1]=='DEPARTMENT_MANAGER' and
                row['department']==doc['department'])

    @staticmethod
    def _log(db,kind,doc_id=None,actor_id=None,invalidated=0):
        generation=OfflineCacheInvalidator._policy_epoch(db)
        row=db.execute('INSERT INTO invalidations(kind,doc_id,actor_id,invalidated,policy_epoch) '
                       'VALUES(?,?,?,?,?)',(kind,doc_id,actor_id,invalidated,generation))
        return row.lastrowid

    def add_synthetic_doc(self,doc,source_sha256):
        if (not isinstance(doc,draft.Document) or not isinstance(source_sha256,str)
            or not _HEX64.fullmatch(source_sha256)
            or draft.actor_slot(doc.owner) is None
            or type(doc.department) is not int or not 1 <= doc.department <= 14
            or draft.actor_slot(doc.owner)[0] != doc.department):
            raise ValueError('invalid fixture')
        # Exercise the canonical T141 validation by requiring no invalid-doc state.
        owner=draft.Actor(doc.owner,doc.department,draft.actor_slot(doc.owner)[1])
        ctx=draft.DecisionContext(document_version=doc.version,acl_epoch=doc.acl_epoch)
        if draft.decide(owner,doc,'VIEW_METADATA',context=ctx)['state'] in ('HOLD_INVALID_DOCUMENT','HOLD_INVALID_ACTOR'):
            raise ValueError('malformed fixture')
        with self._tx() as db:
            if db.execute('SELECT 1 FROM docs WHERE doc_id=?',(doc.doc_id,)).fetchone():
                raise ValueError('fixture exists; never silently replace')
            db.execute('INSERT INTO docs(doc_id,department,owner,classification,source_sha,version,acl_epoch,retired) '
                       'VALUES(?,?,?,?,?,?,?,0)',(doc.doc_id,doc.department,doc.owner,
                        doc.classification,source_sha256,doc.version,doc.acl_epoch))
            for who,op in doc.grants:
                db.execute('INSERT INTO grants(doc_id,actor_id,operation) VALUES(?,?,?)',
                           (doc.doc_id,who,op))
            self._log(db,'INSTALL_SYNTHETIC',doc.doc_id)
        return _out('SIMULATED_FIXTURE_INSTALLED_HOLD')

    def capture(self,actor_id,doc_id,surface,operation,*,now,claimed_approval=None):
        if not isinstance(surface,str) or surface not in SURFACE_ACTIONS:
            return None,_out('HOLD_UNKNOWN_SURFACE')
        if not isinstance(operation,str) or operation not in SURFACE_ACTIONS[surface]:
            return None,_out('HOLD_SURFACE_OPERATION_MISMATCH',surface=surface)
        if not _good_time(now) or claimed_approval is not None:
            return None,_out('HOLD_CLOCK_OR_FORGED_APPROVAL',surface=surface,operation=operation)
        with self._tx() as db:
            a=self._actor(db,actor_id)
            d=self._doc(db,doc_id)
            if (a is None or d is None or a['active']!=1 or d['retired']!=0
                    or a['department']!=d['department']):
                return None,_out('HOLD_SCOPE_OR_REVOKED',surface=surface,operation=operation)
            epoch=self._policy_epoch(db)
            ticket=CacheReceipt(secrets.token_hex(16),actor_id,doc_id,surface,operation,
                   d['source_sha'],a['epoch'],d['version'],d['acl_epoch'],epoch,now,now+TTL)
            db.execute('INSERT INTO receipts VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                tuple(getattr(ticket,k) for k in CacheReceipt.__dataclass_fields__))
            answer=self._review_locked(db,ticket,now)
            return ticket,answer

    @staticmethod
    def _review_locked(db,ticket,now):
        if not isinstance(ticket,CacheReceipt) or not _good_time(now):
            return _out('HOLD_RECEIPT_OR_CLOCK')
        if (not isinstance(ticket.nonce,str) or not _HEX32.fullmatch(ticket.nonce)
            or type(ticket.issued_at) is not int or type(ticket.expires_at) is not int
            or now<ticket.issued_at or now>=ticket.expires_at
            or ticket.expires_at-ticket.issued_at!=TTL):
            return _out('HOLD_EXPIRED_OR_FORGED_RECEIPT')
        if ticket.surface not in SURFACE_ACTIONS or ticket.operation not in SURFACE_ACTIONS[ticket.surface]:
            return _out('HOLD_SURFACE_OPERATION_MISMATCH')
        row=db.execute('SELECT * FROM receipts WHERE nonce=?',(ticket.nonce,)).fetchone()
        if row is None or any(row[k]!=getattr(ticket,k) for k in CacheReceipt.__dataclass_fields__):
            return _out('HOLD_CACHE_INVALIDATED_OR_FORGED',surface=ticket.surface,operation=ticket.operation)
        a=db.execute('SELECT * FROM actors WHERE actor_id=?',(ticket.actor_id,)).fetchone()
        d=db.execute('SELECT * FROM docs WHERE doc_id=?',(ticket.doc_id,)).fetchone()
        p=OfflineCacheInvalidator._policy_epoch(db)
        if (a is None or d is None or a['active']!=1 or d['retired']!=0 or
            a['department']!=d['department'] or
            a['epoch']!=ticket.actor_epoch or d['version']!=ticket.doc_version or
            d['acl_epoch']!=ticket.acl_epoch or p!=ticket.policy_epoch or
            not hmac.compare_digest(d['source_sha'],ticket.source_sha256)):
            return _out('HOLD_STALE_ACL_OR_POLICY',surface=ticket.surface,operation=ticket.operation)
        role=draft.actor_slot(ticket.actor_id)
        if role is None or role[0]!=a['department']:
            return _out('HOLD_ROLE_DRIFT')
        grants=tuple((r['actor_id'],r['operation']) for r in
               db.execute('SELECT actor_id,operation FROM grants WHERE doc_id=? ORDER BY actor_id,operation',
                          (ticket.doc_id,)))
        actor=draft.Actor(ticket.actor_id,a['department'],role[1],active=bool(a['active']),epoch=a['epoch'])
        doc=draft.Document(ticket.doc_id,d['department'],d['owner'],d['classification'],
                           version=d['version'],acl_epoch=d['acl_epoch'],grants=grants)
        ctx=draft.DecisionContext(document_version=doc.version,acl_epoch=doc.acl_epoch,actor_epoch=actor.epoch)
        decision=draft.decide(actor,doc,ticket.operation,context=ctx)
        if any(decision.get(k) is not False for k in ('authorization_granted','document_release_authorized',
                                                      'business_policy_approved')):
            return _out('HOLD_ESCALATION')
        if decision['state']=='POLICY_MATCH_DRAFT_ONLY':
            return _out('DRAFT_MATCH_DENIED',surface=ticket.surface,operation=ticket.operation,match=True)
        return _out('HOLD_DRAFT_'+decision['state'],surface=ticket.surface,operation=ticket.operation)

    def review(self,ticket,*,now,claimed_approval=None):
        if claimed_approval is not None:
            return _out('HOLD_FORGED_APPROVAL')
        try:
            with self._tx() as db:
                return self._review_locked(db,ticket,now)
        except (sqlite3.DatabaseError,ValueError,TypeError,KeyError,AttributeError):
            return _out('HOLD_LOCAL_POLICY_UNAVAILABLE')

    def attempt_effect(self,ticket,executor,*,now,claimed_approval=None):
        if not callable(executor):
            return _out('HOLD_EXECUTOR_NOT_CALLABLE')
        return self.review(ticket,now=now,claimed_approval=claimed_approval)

    def _bump_doc(self,db,doc,*,kind,actor_id=None):
        next_version=doc['version']+1
        next_acl=doc['acl_epoch']+1
        count=db.execute('DELETE FROM receipts WHERE doc_id=?',(doc['doc_id'],)).rowcount
        db.execute('UPDATE docs SET version=?,acl_epoch=? WHERE doc_id=? AND version=? AND acl_epoch=?',
                   (next_version,next_acl,doc['doc_id'],doc['version'],doc['acl_epoch']))
        seq=self._log(db,kind,doc['doc_id'],actor_id,count)
        return _out('SIMULATED_'+kind+'_HOLD',invalidated=count,sequence=seq)

    def mutate_acl(self,manager_id,doc_id,grantee_id,operation,*,grant,expected_doc_version,expected_acl_epoch):
        if (type(grant) is not bool or not isinstance(operation,str) or operation not in draft.READ_PERMISSIONS or
            draft.actor_slot(grantee_id) is None or
            type(expected_doc_version) is not int or type(expected_acl_epoch) is not int):
            return _out('HOLD_MUTATION_INPUT')
        with self._tx() as db:
            d=self._doc(db,doc_id)
            if (d is None or d['retired']!=0 or not self._manager(db,manager_id,d) or
                draft.actor_slot(grantee_id)[0]!=d['department']):
                return _out('HOLD_MANAGER_OR_DEPARTMENT')
            if (d['version']!=expected_doc_version or d['acl_epoch']!=expected_acl_epoch):
                return _out('HOLD_STALE_CAS')
            exists=db.execute('SELECT 1 FROM grants WHERE doc_id=? AND actor_id=? AND operation=?',
                              (doc_id,grantee_id,operation)).fetchone() is not None
            if exists==grant:
                return _out('HOLD_NO_ACL_CHANGE')
            if grant:
                db.execute('INSERT INTO grants VALUES(?,?,?)',(doc_id,grantee_id,operation))
            else:
                db.execute('DELETE FROM grants WHERE doc_id=? AND actor_id=? AND operation=?',
                           (doc_id,grantee_id,operation))
            return self._bump_doc(db,d,kind='ACL_CHANGED',actor_id=grantee_id)

    def change_classification(self,manager_id,doc_id,classification,*,expected_doc_version):
        if classification not in draft.DRAFT_LEVELS or type(expected_doc_version) is not int:
            return _out('HOLD_CLASSIFICATION_INPUT')
        with self._tx() as db:
            d=self._doc(db,doc_id)
            if (d is None or d['retired'] or not self._manager(db,manager_id,d)):
                return _out('HOLD_MANAGER_OR_DOCUMENT')
            if d['version']!=expected_doc_version:
                return _out('HOLD_STALE_CAS')
            if d['classification']==classification:
                return _out('HOLD_NO_CLASSIFICATION_CHANGE')
            db.execute('UPDATE docs SET classification=? WHERE doc_id=?',(classification,doc_id))
            return self._bump_doc(db,d,kind='CLASSIFICATION_CHANGED')

    def change_source(self,manager_id,doc_id,source_sha,*,expected_doc_version):
        if type(source_sha) is not str or not _HEX64.fullmatch(source_sha) or type(expected_doc_version) is not int:
            return _out('HOLD_SOURCE_INPUT')
        with self._tx() as db:
            d=self._doc(db,doc_id)
            if d is None or d['retired'] or not self._manager(db,manager_id,d):
                return _out('HOLD_MANAGER_OR_DOCUMENT')
            if d['version']!=expected_doc_version:
                return _out('HOLD_STALE_CAS')
            if hmac.compare_digest(source_sha,d['source_sha']):
                return _out('HOLD_NO_SOURCE_CHANGE')
            db.execute('UPDATE docs SET source_sha=? WHERE doc_id=?',(source_sha,doc_id))
            return self._bump_doc(db,d,kind='SOURCE_CHANGED')

    def disable_actor(self,manager_id,actor_id):
        with self._tx() as db:
            a=self._actor(db,actor_id)
            if a is None or a['active']!=1:
                return _out('HOLD_ACTOR_UNAVAILABLE')
            manager=self._actor(db,manager_id)
            who=draft.actor_slot(manager_id)
            if (manager is None or manager['active']!=1 or who is None or
                who[1]!='DEPARTMENT_MANAGER' or manager['department']!=a['department']):
                return _out('HOLD_MANAGER_OR_DEPARTMENT')
            n=db.execute('DELETE FROM receipts WHERE actor_id=?',(actor_id,)).rowcount
            db.execute('UPDATE actors SET active=0,epoch=epoch+1 WHERE actor_id=?',(actor_id,))
            seq=self._log(db,'ACTOR_DISABLED',actor_id=actor_id,invalidated=n)
            return _out('SIMULATED_ACTOR_DISABLED_HOLD',invalidated=n,sequence=seq)

    def rotate_policy(self,*,expected_policy_epoch,claimed_approval=None):
        if type(expected_policy_epoch) is not int or claimed_approval is not None:
            return _out('HOLD_POLICY_INPUT_OR_APPROVAL')
        with self._tx() as db:
            g=self._policy_epoch(db)
            if g!=expected_policy_epoch:
                return _out('HOLD_STALE_CAS')
            db.execute('UPDATE policy SET epoch=epoch+1 WHERE id=1')
            n=db.execute('DELETE FROM receipts').rowcount
            seq=self._log(db,'POLICY_ROTATED',invalidated=n)
            return _out('SIMULATED_POLICY_ROTATED_HOLD',invalidated=n,sequence=seq)

    def retire_document(self,manager_id,doc_id,*,expected_doc_version):
        if type(expected_doc_version) is not int:
            return _out('HOLD_RETIRE_INPUT')
        with self._tx() as db:
            d=self._doc(db,doc_id)
            if d is None or d['retired'] or not self._manager(db,manager_id,d):
                return _out('HOLD_MANAGER_OR_DOCUMENT')
            if d['version']!=expected_doc_version:
                return _out('HOLD_STALE_CAS')
            db.execute('UPDATE docs SET retired=1 WHERE doc_id=?',(doc_id,))
            return self._bump_doc(db,d,kind='DOCUMENT_RETIRED')

    def inspect(self):
        with self._tx() as db:
            c=db.execute('SELECT COUNT(*) FROM receipts').fetchone()[0]
            ev=db.execute('SELECT COUNT(*) FROM invalidations').fetchone()[0]
            p=self._policy_epoch(db)
            doc=db.execute('SELECT COUNT(*) FROM docs').fetchone()[0]
            if db.execute('PRAGMA integrity_check').fetchone()[0]!='ok':
                return _out('HOLD_DB_INTEGRITY')
            return {**_out('LOCAL_AUDIT_ONLY_HOLD'),
                'cached_receipt_count':c, 'invalidation_events':ev,
                'policy_epoch':p, 'synthetic_documents':doc}
