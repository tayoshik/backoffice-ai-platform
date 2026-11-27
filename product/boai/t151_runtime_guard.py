"""T151 T118 SQLite-bound deny-only integration support (no Azure).

LOCAL_DEMO is the unchanged synthetic T118 teaching application. Strict
review mode is BOAI_T151_SECURITY_MODE=STRICT. All protected API/Worker
operations are denied in strict mode; there is no permitted release path.
Snapshots are not authorization tokens. Store only hashes and monotonically
increasing epochs. Existing documents and synthetic roles are unapproved.
"""
from __future__ import annotations
from dataclasses import dataclass
import hashlib
import os
import re
import sqlite3

MODE_ENV = 'BOAI_T151_SECURITY_MODE'
DEMO = 'LOCAL_DEMO'
STRICT = 'STRICT'
PROTECTED = frozenset({
    'UPLOAD', 'READ_CONTENT', 'SEARCH', 'SUMMARIZE', 'DOWNLOAD',
    'VIEW_TAGS', 'EDIT_TAGS', 'MANAGE_ACL', 'DELETE', 'PUBLISH',
    'INDEX', 'WORKER_CLAIM', 'WORKER_SETTLE', 'WORKER_FAILURE',
    'BULK_CREATE', 'BULK_STAGE', 'BULK_SEAL', 'BULK_WORKER_CLAIM',
    'BULK_WORKER_SETTLE', 'BULK_WORKER_FAILURE', 'BULK_STATUS', 'READ_AUDIT',
})
HEX32 = re.compile(r'[0-9a-f]{32}\Z')
HEX64 = re.compile(r'[0-9a-f]{64}\Z')


class SafetyHold(RuntimeError):
    code = 'T151_UNAPPROVED_AUTHORIZATION_HOLD'
    def __init__(self):
        super().__init__(self.code)


def mode():
    """Missing env means existing synthetic demo; unknown/empty means STRICT."""
    return DEMO if os.environ.get(MODE_ENV, DEMO) == DEMO else STRICT


def enforce(db, operation, *, actor_id=None, doc_id=None):
    """Guard entrypoint: no approved scan, policy or identity = deny.

    The T118 demonstration remains unchanged unless strict mode is selected.
    Do not call unguarded core/bulk methods in a production deployment.
    """
    if not isinstance(operation, str) or operation not in PROTECTED:
        raise SafetyHold()
    if mode() == STRICT:
        raise SafetyHold()
    return 'LOCAL_DEMO_UNPROTECTED_NOT_PRODUCTION'


def initialize(db):
    """Called in T118 core.initialize's transaction; no existing tables altered."""
    db.execute('''CREATE TABLE IF NOT EXISTS t151_guard_epochs(
      doc_id TEXT PRIMARY KEY, acl_epoch INTEGER NOT NULL DEFAULT 1,
      object_epoch INTEGER NOT NULL DEFAULT 1, revoked INTEGER NOT NULL DEFAULT 0,
      FOREIGN KEY(doc_id) REFERENCES documents(id))''')
    db.execute('''CREATE TABLE IF NOT EXISTS t151_guard_config(
      key TEXT PRIMARY KEY, value INTEGER NOT NULL)''')
    db.execute("INSERT OR IGNORE INTO t151_guard_config(key,value) VALUES('policy_epoch',1)")
    db.execute('''CREATE TABLE IF NOT EXISTS t151_guard_receipts(
      id TEXT PRIMARY KEY, doc_id TEXT NOT NULL, actor_id TEXT NOT NULL,
      object_epoch INTEGER NOT NULL, acl_epoch INTEGER NOT NULL,
      policy_epoch INTEGER NOT NULL, actor_fingerprint TEXT NOT NULL,
      source_sha256 TEXT NOT NULL, document_version INTEGER NOT NULL,
      document_status TEXT NOT NULL, verdict TEXT NOT NULL CHECK(verdict='HOLD'),
      FOREIGN KEY(doc_id) REFERENCES documents(id))''')


def _doc(db, doc_id):
    if not isinstance(doc_id, str) or not HEX32.fullmatch(doc_id):
        return None
    return db.execute('''SELECT id,department,owner,status,version,
                      content_sha256,content FROM documents WHERE id=?''',(doc_id,)).fetchone()


def _epochs(db, doc_id):
    row=db.execute('SELECT acl_epoch,object_epoch,revoked FROM t151_guard_epochs WHERE doc_id=?', (doc_id,)).fetchone()
    return tuple(row) if row else (1,1,0)


def _policy(db):
    return db.execute("SELECT value FROM t151_guard_config WHERE key='policy_epoch'").fetchone()[0]


def _actor_fingerprint(db, actor_id):
    if not isinstance(actor_id,str) or not re.fullmatch(r'ACT-\d\d',actor_id):
        return None
    actor=db.execute('SELECT department,role,synthetic,active FROM actors WHERE id=?',(actor_id,)).fetchone()
    if actor is None or actor[3]!=1 or actor[2]!=1:
        return None
    return hashlib.sha256(repr(tuple(actor)).encode('utf-8')).hexdigest()


def _acl_fingerprint(db, doc_id):
    rows=db.execute('SELECT actor_id,permission FROM document_acl WHERE doc_id=? ORDER BY actor_id', (doc_id,)).fetchall()
    return hashlib.sha256(repr([tuple(x) for x in rows]).encode('utf-8')).hexdigest()


@dataclass(frozen=True)
class HoldReceipt:
    id: str
    doc_id: str
    actor_id: str
    object_epoch: int
    acl_epoch: int
    policy_epoch: int
    actor_fingerprint: str
    source_sha256: str
    acl_fingerprint: str
    document_version: int
    document_status: str


def capture(db, actor_id, doc_id):
    """Issue only a non-authorizing HOLD snapshot; never return content."""
    row=_doc(db,doc_id)
    af=_actor_fingerprint(db,actor_id)
    if row is None or af is None or row['status'] == 'DELETED':
        raise SafetyHold()
    a,o,revoked=_epochs(db,doc_id)
    if revoked:
        raise SafetyHold()
    p=_policy(db)
    source=row['content_sha256']
    if (not isinstance(source,str) or not HEX64.fullmatch(source)
        or not isinstance(row['content'],bytes)
        or hashlib.sha256(row['content']).hexdigest()!=source):
        raise SafetyHold()
    acl=_acl_fingerprint(db,doc_id)
    nonce=hashlib.sha256((doc_id+'|'+actor_id+'|'+str(a)+'|'+str(o)+'|'+str(p)+'|'+acl).encode()).hexdigest()
    receipt=HoldReceipt(nonce,doc_id,actor_id,o,a,p,af,source,acl,row['version'],row['status'])
    db.execute('''INSERT OR REPLACE INTO t151_guard_receipts(id,doc_id,actor_id,
      object_epoch,acl_epoch,policy_epoch,actor_fingerprint,source_sha256,
      document_version,document_status,verdict)
      VALUES(?,?,?,?,?,?,?,?,?,?,'HOLD')''', (nonce,doc_id,actor_id,o,a,p,af,source,row['version'],row['status']))
    return receipt


def review(db,receipt):
    """Always HOLD. Detect stale subject, ACL, source, and policy revisions."""
    if not isinstance(receipt,HoldReceipt):
        return 'HOLD_INVALID_RECEIPT'
    row=_doc(db,receipt.doc_id)
    if row is None or row['status']=='DELETED':
        return 'HOLD_SOURCE_REMOVED'
    reg=db.execute('SELECT 1 FROM t151_guard_receipts WHERE id=? AND verdict=\'HOLD\'', (receipt.id,)).fetchone()
    if reg is None:
        return 'HOLD_RECEIPT_INVALIDATED'
    a,o,revoked=_epochs(db,receipt.doc_id)
    if revoked or (a,o,_policy(db)) != (receipt.acl_epoch,receipt.object_epoch,receipt.policy_epoch):
        return 'HOLD_STALE_GENERATION'
    if (row['content_sha256'] != receipt.source_sha256
        or row['version'] != receipt.document_version
        or row['status'] != receipt.document_status
        or not isinstance(row['content'],bytes)
        or hashlib.sha256(row['content']).hexdigest() != receipt.source_sha256):
        return 'HOLD_SOURCE_CHANGED'
    if _actor_fingerprint(db,receipt.actor_id) != receipt.actor_fingerprint:
        return 'HOLD_SUBJECT_CHANGED'
    if _acl_fingerprint(db,receipt.doc_id) != receipt.acl_fingerprint:
        return 'HOLD_ACL_CHANGED'
    return 'HOLD_POLICY_UNAPPROVED'


def invalidate_acl(db,doc_id):
    """Call within SAME core.set_document_acl SQLite transaction."""
    db.execute('''INSERT INTO t151_guard_epochs(doc_id,acl_epoch,object_epoch)
       VALUES(?,2,1) ON CONFLICT(doc_id) DO UPDATE SET acl_epoch=acl_epoch+1''',(doc_id,))
    db.execute('DELETE FROM t151_guard_receipts WHERE doc_id=?',(doc_id,))


def invalidate_document(db,doc_id,*,retired=False):
    """Call within SAME core.delete_document source mutation transaction."""
    db.execute('''INSERT INTO t151_guard_epochs(doc_id,acl_epoch,object_epoch,revoked)
       VALUES(?,1,2,?) ON CONFLICT(doc_id) DO UPDATE SET
       object_epoch=object_epoch+1,revoked=MAX(revoked,excluded.revoked)''',
       (doc_id, 1 if retired else 0))
    db.execute('DELETE FROM t151_guard_receipts WHERE doc_id=?',(doc_id,))


def invalidate_actor(db,actor_id):
    """Synthetic administrative helper, not connected to Entra JML events."""
    db.execute('DELETE FROM t151_guard_receipts WHERE actor_id=?',(actor_id,))


def rotate_policy(db):
    """Synthetic offline-only policy epoch rotation, not business approval."""
    db.execute("UPDATE t151_guard_config SET value=value+1 WHERE key='policy_epoch'")
    db.execute('DELETE FROM t151_guard_receipts')


def attempt_effect(db,receipt,executor):
    """Never call executor, including for a fresh locally matched receipt."""
    state=review(db,receipt)
    return {'state':state,'executor_called':False,'authorization_granted':False,
            'document_state':'PENDING_SCAN','release':'NO_GO',
            'azure_environment_verified':False,'formal_st':'0/20'}
