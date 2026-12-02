"""BackOffice AI *local development* product core. Python standard library only.

This module deliberately does NOT assert Defender scans, Entra JWT verification,
Azure managed identity, Azure persistence or AI-model summaries.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

DEPARTMENTS = (
    "Human Resources", "Labor Relations", "Accounting", "Finance",
    "Corporate Planning and Management Accounting", "Investor Relations",
    "General Affairs", "Procurement", "Executive Secretariat", "Legal",
    "Compliance and Risk Management", "Internal Audit",
    "Information Systems", "Business Process Improvement",
)
ROLES = ("VIEWER", "REGISTRAR", "DEPARTMENT_MANAGER")
MAX_UPLOAD = 64 * 1024
MAX_ATTEMPTS = 3

class AppError(Exception):
    def __init__(self, status: int, code: str):
        super().__init__(code)
        self.status, self.code = status, code


def strict_json(payload: bytes) -> dict:
    def unique(pairs):
        obj = {}
        for key, value in pairs:
            if key in obj:
                raise ValueError("duplicate JSON key")
            obj[key] = value
        return obj
    parsed = json.loads(payload.decode("utf-8"), object_pairs_hook=unique,
                        parse_constant=lambda _: (_ for _ in ()).throw(ValueError("nonfinite value")))
    if not isinstance(parsed, dict):
        raise ValueError("JSON object required")
    return parsed


def connect(path: str | Path) -> sqlite3.Connection:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(str(p), timeout=10, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA busy_timeout=10000")
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA foreign_keys=ON")
    return db


@contextmanager
def transaction(db):
    db.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        db.rollback()
        raise
    else:
        db.commit()


def initialize(db):
    with transaction(db):
        db.execute("""CREATE TABLE IF NOT EXISTS actors (
          id TEXT PRIMARY KEY, department INTEGER NOT NULL, role TEXT NOT NULL,
          synthetic INTEGER NOT NULL DEFAULT 1, active INTEGER NOT NULL DEFAULT 1
        )""")
        db.execute("""CREATE TABLE IF NOT EXISTS documents (
          id TEXT PRIMARY KEY, department INTEGER NOT NULL, owner TEXT NOT NULL,
          filename TEXT NOT NULL, content BLOB NOT NULL, content_sha256 TEXT NOT NULL,
          status TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1,
          preview256 TEXT, preview5120 TEXT, created_at REAL NOT NULL,
          updated_at REAL NOT NULL
        )""")
        db.execute("""CREATE TABLE IF NOT EXISTS document_acl (
          doc_id TEXT NOT NULL, actor_id TEXT NOT NULL, permission TEXT NOT NULL,
          PRIMARY KEY (doc_id, actor_id),
          FOREIGN KEY(doc_id) REFERENCES documents(id),
          FOREIGN KEY(actor_id) REFERENCES actors(id)
        )""")
        db.execute("""CREATE TABLE IF NOT EXISTS jobs (
          id TEXT PRIMARY KEY, doc_id TEXT NOT NULL, source_version INTEGER NOT NULL,
          status TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
          lease_token TEXT, lease_until REAL NOT NULL DEFAULT 0,
          outcome TEXT, created_at REAL NOT NULL,
          FOREIGN KEY(doc_id) REFERENCES documents(id)
        )""")
        db.execute("""CREATE TABLE IF NOT EXISTS audit (
          id INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL, actor_id TEXT NOT NULL,
          department INTEGER NOT NULL, action TEXT NOT NULL, doc_id TEXT, result TEXT NOT NULL
        )""")
        # Only synthetic actors are seeded. No real Entra identity mapping is assumed.
        from . import bulk
        bulk.initialize(db)
        from . import t151_runtime_guard
        t151_runtime_guard.initialize(db)
        for i in range(14):
            for j, role in enumerate(ROLES):
                actor = f"ACT-{i * 3 + j + 1:02d}"
                db.execute("INSERT OR IGNORE INTO actors(id,department,role) VALUES(?,?,?)", (actor, i + 1, role))


def _t151_hold(db, action, actor_id=None, doc_id=None):
    """Deny-only boundary in STRICT mode; legacy demo remains unapproved."""
    from . import t151_runtime_guard as guard
    try:
        return guard.enforce(db, action, actor_id=actor_id, doc_id=doc_id)
    except guard.SafetyHold:
        raise AppError(423, guard.SafetyHold.code) from None


def actor_for(db, actor_id: str) -> dict:
    row = db.execute("SELECT * FROM actors WHERE id=? AND active=1", (actor_id,)).fetchone()
    if row is None:
        raise AppError(401, "UNAUTHORIZED")
    return dict(row)


def audit(db, actor, action, doc_id, result):
    db.execute("INSERT INTO audit(at,actor_id,department,action,doc_id,result) VALUES(?,?,?,?,?,?)",
               (time.time(), actor["id"], actor["department"], action, doc_id, result))


def valid_filename(name):
    return (isinstance(name, str) and 1 <= len(name) <= 120
            and name.lower().endswith((".txt", ".md"))
            and not any(c in name for c in ("/", "\\", "\x00", "\r", "\n"))
            and name not in (".", ".."))


def upload(db, actor_id, filename, content: str):
    _t151_hold(db, 'UPLOAD', actor_id)
    actor = actor_for(db, actor_id)
    if actor["role"] not in ("REGISTRAR", "DEPARTMENT_MANAGER"):
        raise AppError(403, "ROLE_DENIED")
    if not valid_filename(filename) or not isinstance(content, str):
        raise AppError(400, "INVALID_DOCUMENT")
    data = content.encode("utf-8")
    if not data or len(data) > MAX_UPLOAD or "\x00" in content:
        raise AppError(413, "DOCUMENT_SIZE_OR_CONTENT_INVALID")
    digest = hashlib.sha256(data).hexdigest()
    doc_id, job_id, now = uuid.uuid4().hex, uuid.uuid4().hex, time.time()
    with transaction(db):
        old = db.execute("SELECT 1 FROM documents WHERE department=? AND content_sha256=? AND status!='DELETED' LIMIT 1",
                         (actor["department"], digest)).fetchone()
        if old:
            raise AppError(409, "DUPLICATE_DOCUMENT_IN_DEPARTMENT")
        db.execute("""INSERT INTO documents
          (id,department,owner,filename,content,content_sha256,status,created_at,updated_at)
          VALUES(?,?,?,?,?,?,'PENDING_DEV_SCAN',?,?)""",
          (doc_id, actor["department"], actor_id, filename, data, digest, now, now))
        db.execute("INSERT INTO document_acl(doc_id,actor_id,permission) VALUES(?,?,'READ')", (doc_id, actor_id))
        db.execute("INSERT INTO jobs(id,doc_id,source_version,status,created_at) VALUES(?,?,1,'QUEUED',?)",
                   (job_id, doc_id, now))
        audit(db, actor, "UPLOAD", doc_id, "QUEUED_DEV_ONLY")
    return {"id": doc_id, "status": "PENDING_DEV_SCAN", "version": 1,
            "safety": "LOCAL_SYNTHETIC_SCAN_ONLY"}


def _visible(db, actor_id, doc_id):
    actor = actor_for(db, actor_id)
    row = db.execute("SELECT * FROM documents WHERE id=? AND department=? AND status!='DELETED'",
                     (doc_id, actor["department"])).fetchone()
    if not row:
        # No foreign-department metadata, existence hint, or side effect.
        raise AppError(404, "NOT_FOUND")
    if actor["role"] != "DEPARTMENT_MANAGER" and actor_id != row["owner"]:
        allowed = db.execute("""SELECT 1 FROM document_acl
             WHERE doc_id=? AND actor_id=? AND permission='READ'""",
             (doc_id, actor_id)).fetchone()
        if allowed is None:
            raise AppError(404, "NOT_FOUND")
    return actor, row


def public_doc(row):
    return {"id": row["id"], "filename": row["filename"], "status": row["status"],
            "version": row["version"], "department": row["department"],
            "preview256": row["preview256"], "preview5120": row["preview5120"],
            "summary_quality": ("TEXT_EXTRACTION_UNAVAILABLE" if row["status"] == "EXTRACTION_UNAVAILABLE_DEV_ONLY" else "EXTRACTIVE_PREVIEW_NOT_AI"),
            "malware_scan": "SYNTHETIC_NOT_DEFENDER"}


def get_document(db, actor_id, doc_id):
    _t151_hold(db, 'READ_CONTENT', actor_id, doc_id)
    _, row = _visible(db, actor_id, doc_id)
    return public_doc(row)


def list_documents(db, actor_id, query=""):
    _t151_hold(db, 'SEARCH', actor_id)
    actor = actor_for(db, actor_id)
    if not isinstance(query, str) or len(query) > 200:
        raise AppError(400, "INVALID_SEARCH_QUERY")
    escaped = query.lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    term = f"%{escaped}%"
    rows = db.execute("""SELECT d.* FROM documents AS d
      WHERE d.department=? AND d.status!='DELETED'
      AND (?='DEPARTMENT_MANAGER' OR d.owner=?
           OR EXISTS (SELECT 1 FROM document_acl AS a WHERE a.doc_id=d.id
                      AND a.actor_id=? AND a.permission='READ'))
      AND (lower(d.filename) LIKE ? ESCAPE '\\' OR lower(coalesce(d.preview5120,'')) LIKE ? ESCAPE '\\')
      ORDER BY d.created_at DESC LIMIT 100""", (actor["department"], actor["role"], actor_id, actor_id, term, term)).fetchall()
    return [public_doc(row) for row in rows]


def set_document_acl(db, manager_id, doc_id, grantee_id, grant: bool):
    """Document-scoped provisional read ACL; only same-department manager may edit."""
    _t151_hold(db, 'MANAGE_ACL', manager_id, doc_id)
    actor = actor_for(db, manager_id)
    if actor["role"] != "DEPARTMENT_MANAGER":
        raise AppError(403, "ROLE_DENIED")
    if type(grant) is not bool:
        raise AppError(400, "INVALID_GRANT_FLAG")
    with transaction(db):
        _, doc = _visible(db, manager_id, doc_id)
        target = actor_for(db, grantee_id)
        if target["department"] != doc["department"]:
            # Do not allow cross-department grants in this provisional model.
            raise AppError(404, "NOT_FOUND")
        if grantee_id == doc["owner"] and not grant:
            raise AppError(409, "OWNER_GRANT_REQUIRED")
        if grant:
            db.execute("""INSERT INTO document_acl(doc_id,actor_id,permission)
               VALUES(?,?,'READ') ON CONFLICT(doc_id,actor_id)
               DO UPDATE SET permission='READ'""", (doc_id, grantee_id))
        else:
            db.execute("DELETE FROM document_acl WHERE doc_id=? AND actor_id=?", (doc_id, grantee_id))
        # Invalidate synthetic cached HOLD receipts within the same SQL commit.
        from . import t151_runtime_guard
        t151_runtime_guard.invalidate_acl(db, doc_id)
        audit(db, actor, "ACL_GRANT" if grant else "ACL_REVOKE", doc_id, "APPLIED")
    return {"document_id": doc_id, "changed": True, "permission": "READ" if grant else "REVOKED"}


def delete_document(db, actor_id, doc_id):
    _t151_hold(db, 'DELETE', actor_id, doc_id)
    actor = actor_for(db, actor_id)
    if actor["role"] != "DEPARTMENT_MANAGER":
        raise AppError(403, "ROLE_DENIED")
    with transaction(db):
        _, row = _visible(db, actor_id, doc_id)
        db.execute("""UPDATE documents SET status='DELETED', version=version+1,
           content=x'', preview256=NULL, preview5120=NULL, updated_at=?
           WHERE id=? AND department=? AND version=?""",
           (time.time(), doc_id, actor["department"], row["version"]))
        from . import t151_runtime_guard
        t151_runtime_guard.invalidate_document(db, doc_id, retired=True)
        audit(db, actor, "DELETE", doc_id, "TOMBSTONED")
    return {"deleted": True, "id": doc_id}


def audit_events(db, actor_id):
    _t151_hold(db, 'READ_AUDIT', actor_id)
    actor = actor_for(db, actor_id)
    if actor["role"] != "DEPARTMENT_MANAGER":
        raise AppError(403, "ROLE_DENIED")
    return [dict(row) for row in db.execute("""SELECT at,actor_id,department,action,doc_id,result
      FROM audit WHERE department=? ORDER BY id DESC LIMIT 100""", (actor["department"],))]


def claim_job(db, *, now=None, lease_seconds=30):
    _t151_hold(db, 'WORKER_CLAIM')
    now = time.time() if now is None else now
    with transaction(db):
        # Retire all due, exhausted leases atomically, then continue to another
        # runnable job in the SAME claim. A terminal head must not starve others.
        db.execute("""UPDATE jobs SET status='DLQ',outcome='ATTEMPT_LIMIT',
           lease_token=NULL,lease_until=0 WHERE attempts>=?
           AND (status='QUEUED' OR (status='LEASED' AND lease_until<=?))""",
           (MAX_ATTEMPTS, now))
        row = db.execute("""SELECT * FROM jobs
           WHERE (status='QUEUED' OR (status='LEASED' AND lease_until<=?))
           AND attempts < ? ORDER BY created_at LIMIT 1""",
           (now, MAX_ATTEMPTS)).fetchone()
        if row is None:
            return None
        token = secrets.token_hex(24)
        db.execute("""UPDATE jobs SET status='LEASED', attempts=attempts+1,
          lease_token=?,lease_until=? WHERE id=?""", (token, now + lease_seconds, row["id"]))
        return {"id": row["id"], "doc_id": row["doc_id"],
                "source_version": row["source_version"], "lease_token": token,
                "lease_until": now + lease_seconds}


def _preview(content: bytes):
    text = content.decode("utf-8", errors="strict")
    text = " ".join(text.split())
    return text[:256], text[:5120]


def settle_job(db, claim, *, now=None):
    _t151_hold(db, 'WORKER_SETTLE')
    now = time.time() if now is None else now
    with transaction(db):
        job = db.execute("SELECT * FROM jobs WHERE id=?", (claim["id"],)).fetchone()
        if (not job or job["status"] != "LEASED"
                or not hmac.compare_digest(job["lease_token"] or "", claim["lease_token"])
                or job["lease_until"] <= now):
            return "STALE_LEASE_REJECTED"
        doc = db.execute("SELECT * FROM documents WHERE id=?", (claim["doc_id"],)).fetchone()
        if not doc or doc["status"] != "PENDING_DEV_SCAN" or doc["version"] != claim["source_version"]:
            outcome = "STALE_SOURCE_NO_WRITE"
        elif b"EICAR-STANDARD-ANTIVIRUS-TEST-FILE" in doc["content"]:
            # This is an explicit SYNTHETIC test-marker, not real antivirus scanning.
            db.execute("""UPDATE documents SET status='DEV_TEST_QUARANTINED',version=version+1,
                preview256=NULL,preview5120=NULL,updated_at=? WHERE id=? AND version=?""",
                (now, doc["id"], doc["version"]))
            outcome = "DEV_TEST_QUARANTINED"
        else:
            from . import formats
            p256, p5120, has_text = formats.extract_preview(doc["filename"],doc["content"])
            next_state = 'PREVIEW_READY_DEV_ONLY' if has_text else 'EXTRACTION_UNAVAILABLE_DEV_ONLY'
            updated = db.execute("""UPDATE documents SET status=?,
                preview256=?,preview5120=?,version=version+1,updated_at=?
                WHERE id=? AND version=? AND status='PENDING_DEV_SCAN'""",
                (next_state,p256, p5120, now, doc["id"], doc["version"]))
            outcome = ("EXTRACTIVE_PREVIEW_READY" if has_text else "EXTRACTION_UNAVAILABLE") if updated.rowcount == 1 else "CAS_REJECTED"
        db.execute("UPDATE jobs SET status='DONE',outcome=?,lease_token=NULL WHERE id=?", (outcome, job["id"]))
        if doc and outcome != "STALE_SOURCE_NO_WRITE":
            audit(db, {"id": "DEV-WORKER", "department": doc["department"]}, "WORKER", doc["id"], outcome)
        return outcome


def fail_job(db, claim, *, now=None):
    _t151_hold(db, 'WORKER_FAILURE')
    now = time.time() if now is None else now
    with transaction(db):
        row = db.execute("SELECT * FROM jobs WHERE id=?", (claim["id"],)).fetchone()
        if (not row or row["status"] != "LEASED"
                or row["lease_until"] <= now
                or row["lease_token"] != claim["lease_token"]):
            return "STALE_LEASE_REJECTED"
        status = "DLQ" if row["attempts"] >= MAX_ATTEMPTS else "QUEUED"
        db.execute("UPDATE jobs SET status=?,outcome='DEV_FAILURE',lease_token=NULL,lease_until=0 WHERE id=?",
                   (status, row["id"]))
        return status


def process_once(db, *, inject_failure=False):
    claim = claim_job(db)
    if claim is None:
        return "IDLE"
    if inject_failure:
        return fail_job(db, claim)
    try:
        return settle_job(db, claim)
    except Exception:
        fail_job(db, claim)
        raise


def readiness():
    return {"status": "LOCAL_DEVELOPMENT_ONLY", "real_sut": "NOT_ATTESTED",
            "real_entra": "NOT_IMPLEMENTED", "azure_persistence": "NOT_IMPLEMENTED",
            "defender_delivery": "NOT_IMPLEMENTED", "ai_summaries": "NOT_IMPLEMENTED",
            "formal_st": "0/20", "release": "NO_GO",
            "t151_strict_deny_only": __import__('os').environ.get('BOAI_T151_SECURITY_MODE') == 'STRICT',
            "t151_business_authorized": False}
