"""Durable local bulk ingestion for *synthetic, loopback-only* development.

SQLite commits each accepted item separately; completion atomically creates the
same document/ACL/job/audit records used by the existing single-file path.
No Azure identity, Defender scan, or cloud durability is implied.
"""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import sqlite3
import time
import uuid
from . import core, formats

MAX_PENDING_ITEMS = 2000  # backpressure: bounded unprocessed staged content
MAX_BATCH_ITEMS = 1000000  # intake is paced, not uploaded in one request
MAX_IMPORT_ATTEMPTS = 5
ID = re.compile(r"[0-9a-f]{32}\Z")
ITEM_KEY = re.compile(r"[a-zA-Z0-9._-]{1,128}\Z")


def initialize(db):
    # Called from core.initialize() while its initial SQLite transaction is open.
    db.execute("""CREATE TABLE IF NOT EXISTS batches (
      id TEXT PRIMARY KEY, owner TEXT NOT NULL, department INTEGER NOT NULL,
      state TEXT NOT NULL CHECK(state IN ('OPEN','SEALED')),
      created_at REAL NOT NULL, sealed_at REAL,
      FOREIGN KEY(owner) REFERENCES actors(id)
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS batch_items (
      id TEXT PRIMARY KEY, batch_id TEXT NOT NULL, client_key TEXT NOT NULL,
      filename TEXT NOT NULL, content BLOB, content_sha256 TEXT NOT NULL,
      state TEXT NOT NULL CHECK(state IN ('QUEUED','LEASED','IMPORTED','DUPLICATE','FAILED')),
      attempts INTEGER NOT NULL DEFAULT 0, next_attempt_at REAL NOT NULL DEFAULT 0,
      lease_token TEXT, lease_until REAL NOT NULL DEFAULT 0, doc_id TEXT,
      error_code TEXT, created_at REAL NOT NULL, updated_at REAL NOT NULL,
      UNIQUE(batch_id,client_key),
      FOREIGN KEY(batch_id) REFERENCES batches(id),
      FOREIGN KEY(doc_id) REFERENCES documents(id)
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS archive_intakes (
      batch_id TEXT NOT NULL, client_key TEXT NOT NULL, filename TEXT NOT NULL,
      archive_sha256 TEXT NOT NULL, member_count INTEGER NOT NULL, created_at REAL NOT NULL,
      PRIMARY KEY(batch_id,client_key),
      FOREIGN KEY(batch_id) REFERENCES batches(id)
    )""")
    db.execute("CREATE INDEX IF NOT EXISTS idx_bulk_work ON batch_items(state,next_attempt_at,created_at)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_bulk_batch ON batch_items(batch_id,state)")


def _uploader(db, actor_id):
    core._t151_hold(db, 'BULK_STAGE', actor_id)
    actor = core.actor_for(db, actor_id)
    if actor['role'] not in ('REGISTRAR', 'DEPARTMENT_MANAGER'):
        raise core.AppError(403, 'ROLE_DENIED')
    return actor


def _batch(db, actor_id, batch_id, require_owner=False):
    core._t151_hold(db, 'BULK_STATUS', actor_id)
    actor = core.actor_for(db, actor_id)
    if not isinstance(batch_id,str) or not ID.fullmatch(batch_id):
        raise core.AppError(404, 'NOT_FOUND')
    row = db.execute("SELECT * FROM batches WHERE id=? AND department=?", (batch_id,actor['department'])).fetchone()
    if row is None or (row['owner'] != actor_id and (require_owner or actor['role'] != 'DEPARTMENT_MANAGER')):
        raise core.AppError(404, 'NOT_FOUND')
    return actor, row


def create_batch(db, actor_id):
    actor = _uploader(db, actor_id)
    ident, now = uuid.uuid4().hex, time.time()
    with core.transaction(db):
        db.execute("INSERT INTO batches(id,owner,department,state,created_at) VALUES(?,?,?,'OPEN',?)",
                   (ident,actor_id,actor['department'],now))
    return {'batch_id':ident,'state':'OPEN','durable_after_response':True,
            'note':'LOCAL_SQLITE_ONLY; NO_CLOUD_DURABILITY'}


def _stage_item_locked(db, actor_id, batch_id, client_key, filename, data):
    """Caller MUST hold core.transaction; all ZIP children commit together."""
    _, batch = _batch(db,actor_id,batch_id,require_owner=True)
    digest = hashlib.sha256(data).hexdigest()
    old = db.execute("SELECT * FROM batch_items WHERE batch_id=? AND client_key=?",
                     (batch_id,client_key)).fetchone()
    if old:
        if old['filename'] != filename or old['content_sha256'] != digest:
            raise core.AppError(409,'IDEMPOTENCY_KEY_CONFLICT')
        return {'item_id':old['id'],'state':old['state'],'idempotent_replay':True}
    if batch['state'] != 'OPEN':
        raise core.AppError(409,'BATCH_ALREADY_SEALED')
    total = db.execute("SELECT COUNT(*) FROM batch_items WHERE batch_id=?",(batch_id,)).fetchone()[0]
    if total >= MAX_BATCH_ITEMS:
        raise core.AppError(413,'BATCH_ITEM_LIMIT')
    pending = db.execute("SELECT COUNT(*) FROM batch_items WHERE state IN ('QUEUED','LEASED')").fetchone()[0]
    if pending >= MAX_PENDING_ITEMS:
        raise core.AppError(429,'BACKPRESSURE_RETRY_LATER')
    ident, now = uuid.uuid4().hex, time.time()
    db.execute("""INSERT INTO batch_items
      (id,batch_id,client_key,filename,content,content_sha256,state,created_at,updated_at)
      VALUES(?,?,?,?,?,?,'QUEUED',?,?)""",
      (ident,batch_id,client_key,filename,data,digest,now,now))
    return {'item_id':ident,'state':'QUEUED','idempotent_replay':False}


def stage_item(db, actor_id, batch_id, client_key, filename, content):
    _uploader(db, actor_id)
    if not isinstance(client_key,str) or not ITEM_KEY.fullmatch(client_key):
        raise core.AppError(400,'INVALID_CLIENT_ITEM_KEY')
    if isinstance(content,str):
        # Preserve T117 64KiB text-only JSON compatibility.
        if not core.valid_filename(filename):
            raise core.AppError(400,'INVALID_DOCUMENT')
        data = content.encode('utf-8')
        if not data or len(data) > core.MAX_UPLOAD or '\x00' in content:
            raise core.AppError(413,'DOCUMENT_SIZE_OR_CONTENT_INVALID')
    elif isinstance(content,bytes):
        try: formats.validate_document(filename,content)
        except formats.FormatError as exc: raise core.AppError(400,exc.code) from None
        data = content
    else:
        raise core.AppError(400,'INVALID_DOCUMENT')
    with core.transaction(db):
        return _stage_item_locked(db,actor_id,batch_id,client_key,filename,data)


def stage_archive(db, actor_id, batch_id, client_key, filename, content):
    """Atomically stage bounded ZIP children; repeat produces identical child ids."""
    _uploader(db,actor_id)
    if not isinstance(client_key,str) or not ITEM_KEY.fullmatch(client_key):
        raise core.AppError(400,'INVALID_CLIENT_ITEM_KEY')
    if not isinstance(filename,str) or not filename.lower().endswith('.zip'):
        raise core.AppError(400,'INVALID_ARCHIVE_FILENAME')
    try:
        if formats.suffix(filename) != '.zip': raise formats.FormatError('INVALID_ARCHIVE_FILENAME')
        members = formats.expand_upload_zip(content)
    except formats.FormatError as exc: raise core.AppError(400,exc.code) from None
    result = []
    # Preserve parent archive identity in idempotency key to avoid collisions.
    archive_digest = hashlib.sha256(content).hexdigest()
    with core.transaction(db):
        _batch(db,actor_id,batch_id,require_owner=True)
        old_archive=db.execute("SELECT * FROM archive_intakes WHERE batch_id=? AND client_key=?",
                               (batch_id,client_key)).fetchone()
        if old_archive and (old_archive['filename'] != filename or old_archive['archive_sha256'] != archive_digest or old_archive['member_count'] != len(members)):
            raise core.AppError(409,'IDEMPOTENCY_KEY_CONFLICT')
        if old_archive is None:
            db.execute("""INSERT INTO archive_intakes
              (batch_id,client_key,filename,archive_sha256,member_count,created_at)
              VALUES(?,?,?,?,?,?)""",(batch_id,client_key,filename,archive_digest,len(members),time.time()))
        for original, leaf, data in members:
            key = hashlib.sha256((client_key + '\0' + archive_digest + '\0' + original).encode('utf-8')).hexdigest()
            result.append(_stage_item_locked(db,actor_id,batch_id,key,leaf,data))
    return {'archive_sha256':archive_digest,'members':len(result),
            'accepted':sum(not item['idempotent_replay'] for item in result),
            'idempotent_replay':all(item['idempotent_replay'] for item in result)}


def seal_batch(db, actor_id, batch_id):
    _uploader(db,actor_id)
    with core.transaction(db):
        _,row = _batch(db,actor_id,batch_id,require_owner=True)
        if row['state'] == 'OPEN':
            db.execute("UPDATE batches SET state='SEALED',sealed_at=? WHERE id=?",(time.time(),batch_id))
    return batch_status(db,actor_id,batch_id)


def list_batches(db, actor_id, limit=30):
    core._t151_hold(db, 'BULK_STATUS', actor_id)
    actor = core.actor_for(db,actor_id)
    if actor['role']=='DEPARTMENT_MANAGER':
        rows=db.execute('SELECT id FROM batches WHERE department=? ORDER BY created_at DESC LIMIT ?',
                        (actor['department'],limit)).fetchall()
    else:
        rows=db.execute('SELECT id FROM batches WHERE owner=? ORDER BY created_at DESC LIMIT ?',
                        (actor_id,limit)).fetchall()
    return [batch_status(db,actor_id,r['id']) for r in rows]


def list_batch_items(db, actor_id, batch_id, *, offset=0, limit=100):
    """Bounded, authorized per-file status; NEVER include document content."""
    _batch(db,actor_id,batch_id)
    if type(offset) is not int or offset<0 or offset>1000000 or type(limit) is not int or not 1<=limit<=100:
        raise core.AppError(400,'INVALID_PAGINATION')
    rows=db.execute("""SELECT id,filename,state,attempts,error_code,doc_id FROM batch_items
        WHERE batch_id=? ORDER BY created_at,id LIMIT ? OFFSET ?""",(batch_id,limit,offset)).fetchall()
    return {'batch_id':batch_id,'offset':offset,'limit':limit,
            'items':[dict(r) for r in rows]}


def batch_status(db, actor_id, batch_id):
    _,batch = _batch(db,actor_id,batch_id)
    # Aggregate inside SQLite: O(1) Python memory even for millions of items.
    row = db.execute("""SELECT COUNT(*) AS received,
      COALESCE(SUM(CASE WHEN i.state IN ('QUEUED','LEASED') THEN 1 ELSE 0 END),0) AS waiting_ingest,
      COALESCE(SUM(CASE WHEN i.state='IMPORTED' THEN 1 ELSE 0 END),0) AS imported,
      COALESCE(SUM(CASE WHEN i.state='DUPLICATE' THEN 1 ELSE 0 END),0) AS duplicate,
      COALESCE(SUM(CASE WHEN i.state='FAILED' THEN 1 ELSE 0 END),0) AS failed_ingest,
      COALESCE(SUM(CASE WHEN i.state='IMPORTED' AND d.status IN ('PREVIEW_READY_DEV_ONLY','DELETED')
           THEN 1 ELSE 0 END),0) AS processed,
      COALESCE(SUM(CASE WHEN i.state='IMPORTED' AND d.status='EXTRACTION_UNAVAILABLE_DEV_ONLY'
           THEN 1 ELSE 0 END),0) AS extraction_unavailable,
      COALESCE(SUM(CASE WHEN i.state='IMPORTED' AND d.status='DEV_TEST_QUARANTINED'
           THEN 1 ELSE 0 END),0) AS quarantined,
      COALESCE(SUM(CASE WHEN i.state='IMPORTED' AND d.status NOT IN
           ('PREVIEW_READY_DEV_ONLY','DELETED','DEV_TEST_QUARANTINED','EXTRACTION_UNAVAILABLE_DEV_ONLY')
           AND EXISTS(SELECT 1 FROM jobs j WHERE j.doc_id=i.doc_id AND j.status='DLQ')
           THEN 1 ELSE 0 END),0) AS failed_processing,
      COALESCE(SUM(CASE WHEN i.state='IMPORTED' AND d.status NOT IN
           ('PREVIEW_READY_DEV_ONLY','DELETED','DEV_TEST_QUARANTINED','EXTRACTION_UNAVAILABLE_DEV_ONLY')
           AND NOT EXISTS(SELECT 1 FROM jobs j WHERE j.doc_id=i.doc_id AND j.status='DLQ')
           THEN 1 ELSE 0 END),0) AS processing
      FROM batch_items i LEFT JOIN documents d ON d.id=i.doc_id
      WHERE i.batch_id=?""",(batch_id,)).fetchone()
    counts = dict(row)
    busy=counts['waiting_ingest']+counts['processing']
    failed=counts['failed_ingest']+counts['failed_processing']+counts['quarantined']+counts['duplicate']+counts['extraction_unavailable']
    state=('UPLOADING' if batch['state']=='OPEN' else 'PROCESSING' if busy else
           'COMPLETED_WITH_ISSUES' if failed else 'COMPLETED')
    return {'batch_id':batch_id,'state':state,'upload_sealed':batch['state']=='SEALED',
            'counts':counts,'released_for_production':False}


def claim_item(db, *, now=None,lease_seconds=30):
    core._t151_hold(db, 'BULK_WORKER_CLAIM')
    now=time.time() if now is None else now
    with core.transaction(db):
        # One item per transaction keeps memory bounded and batch imports restartable.
        # Terminal due rows are retired in this transaction before selecting
        # the next eligible item, avoiding starvation behind an exhausted head.
        db.execute("""UPDATE batch_items SET state='FAILED',content=NULL,
           error_code='ATTEMPT_LIMIT',lease_token=NULL,lease_until=0,updated_at=?
           WHERE attempts>=? AND ((state='QUEUED' AND next_attempt_at<=?)
              OR (state='LEASED' AND lease_until<=?))""",
           (now,MAX_IMPORT_ATTEMPTS,now,now))
        row=db.execute("""SELECT * FROM batch_items WHERE
           ((state='QUEUED' AND next_attempt_at<=?) OR
            (state='LEASED' AND lease_until<=?))
           AND attempts < ? ORDER BY created_at LIMIT 1""",
           (now,now,MAX_IMPORT_ATTEMPTS)).fetchone()
        if row is None: return None
        token=secrets.token_hex(24)
        db.execute("""UPDATE batch_items SET state='LEASED', attempts=attempts+1,
           lease_token=?,lease_until=?,updated_at=? WHERE id=?""",(token,now+lease_seconds,now,row['id']))
    return {'id':row['id'],'lease_token':token,'lease_until':now+lease_seconds}


def settle_item(db, claim, *, now=None):
    core._t151_hold(db, 'BULK_WORKER_SETTLE')
    now=time.time() if now is None else now
    with core.transaction(db):
        row=db.execute("""SELECT i.*,b.owner,b.department FROM batch_items i
           JOIN batches b ON i.batch_id=b.id WHERE i.id=?""",(claim['id'],)).fetchone()
        if (row is None or row['state']!='LEASED' or row['lease_until']<=now or
            not hmac.compare_digest(row['lease_token'] or '',claim['lease_token'])):
            return 'STALE_LEASE_REJECTED'
        data=row['content']
        if data is None or hashlib.sha256(data).hexdigest()!=row['content_sha256']:
            db.execute("""UPDATE batch_items SET state='FAILED',content=NULL,
              error_code='STAGED_DATA_INTEGRITY_MISMATCH',lease_token=NULL,updated_at=? WHERE id=?""",(now,row['id']))
            return 'STAGED_DATA_INTEGRITY_MISMATCH'
        try:
            actor=core.actor_for(db,row['owner'])
        except core.AppError:
            actor=None
        if actor is None or actor['department']!=row['department'] or actor['role'] not in ('REGISTRAR','DEPARTMENT_MANAGER'):
            db.execute("UPDATE batch_items SET state='FAILED',content=NULL,error_code='SOURCE_ACTOR_REVOKED',lease_token=NULL,updated_at=? WHERE id=?",(now,row['id']))
            return 'SOURCE_ACTOR_REVOKED'
        duplicate=db.execute("""SELECT 1 FROM documents WHERE department=? AND content_sha256=?
           AND status!='DELETED' LIMIT 1""",(row['department'],row['content_sha256'])).fetchone()
        if duplicate:
            db.execute("""UPDATE batch_items SET state='DUPLICATE',content=NULL,
               error_code='DUPLICATE_DOCUMENT_IN_DEPARTMENT',lease_token=NULL,updated_at=? WHERE id=?""",(now,row['id']))
            return 'DUPLICATE'
        doc_id,job_id=uuid.uuid4().hex,uuid.uuid4().hex
        db.execute("""INSERT INTO documents(id,department,owner,filename,content,content_sha256,
              status,created_at,updated_at) VALUES(?,?,?,?,?,?,'PENDING_DEV_SCAN',?,?)""",
              (doc_id,row['department'],row['owner'],row['filename'],data,row['content_sha256'],now,now))
        db.execute("INSERT INTO document_acl(doc_id,actor_id,permission) VALUES(?,?,'READ')",(doc_id,row['owner']))
        db.execute("INSERT INTO jobs(id,doc_id,source_version,status,created_at) VALUES(?,?,1,'QUEUED',?)",
                   (job_id,doc_id,now))
        core.audit(db,actor,'BULK_UPLOAD',doc_id,'QUEUED_DEV_ONLY')
        db.execute("""UPDATE batch_items SET state='IMPORTED',content=NULL,doc_id=?,
            error_code=NULL,lease_token=NULL,updated_at=? WHERE id=?""",(doc_id,now,row['id']))
        return 'IMPORTED'


def fail_item(db, claim, *, now=None):
    core._t151_hold(db, 'BULK_WORKER_FAILURE')
    now=time.time() if now is None else now
    with core.transaction(db):
        row=db.execute("SELECT * FROM batch_items WHERE id=?",(claim['id'],)).fetchone()
        if (row is None or row['state']!='LEASED' or row['lease_until']<=now
            or not hmac.compare_digest(row['lease_token'] or '',claim['lease_token'])):
            return 'STALE_LEASE_REJECTED'
        if row['attempts']>=MAX_IMPORT_ATTEMPTS:
            status='FAILED';delay=0
        else:
            status='QUEUED';delay=min(60,2**row['attempts'])
        db.execute("""UPDATE batch_items SET state=?,next_attempt_at=?,lease_until=0,
               lease_token=NULL,error_code='TRANSIENT_INGEST_ERROR',updated_at=?,
               content=CASE WHEN ?='FAILED' THEN NULL ELSE content END WHERE id=?""",
               (status,now+delay,now,status,row['id']))
        return status


def process_ingest_once(db, *, inject_failure=False):
    claim=claim_item(db)
    if claim is None: return 'IDLE'
    if inject_failure: return fail_item(db,claim)
    try:
        return settle_item(db,claim)
    except (sqlite3.OperationalError,sqlite3.DatabaseError):
        fail_item(db,claim)
        return 'RETRY_SCHEDULED'
