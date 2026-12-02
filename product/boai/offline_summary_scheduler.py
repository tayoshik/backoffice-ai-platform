"""T149: deny-only, synthetic summary work scheduling and cost reservations.

A local *capacity planning* exercise. Never calls a model, Azure, Entra or a
publication executor. Source fixtures require T147/T148 marker and exact hash.
All budget amounts are hypothetical integer micro-units, NOT cloud invoices.
Only metadata and SHA-256 are persisted. No text, prompts or model outputs.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import hmac
import os
from pathlib import Path
import re
import secrets
import sqlite3
import stat
from contextlib import contextmanager

from .provisional_classification import actor_slot, SYNTHETIC_IDENTITY
from .summary_variants import Variant
from .summary_quality_gate import generate_and_review

_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9._:-]{3,63}\Z')
_HEX = re.compile(r'[0-9a-f]{64}\Z')
_OPEN = ('QUEUED', 'LEASED', 'RETRY_WAIT')
_DONE = ('SIMULATED_DONE', 'SIMULATED_DLQ', 'CANCELLED')


@dataclass(frozen=True)
class DryRunLimits:
    """Not a real tenant quota, currency conversion, or provider price list."""
    global_queue: int = 12
    department_queue: int = 4
    global_dispatch_per_minute: int = 6
    department_dispatch_per_minute: int = 2
    global_budget_micro: int = 120_000
    department_budget_micro: int = 20_000
    max_attempts: int = 3
    lease_seconds: int = 30
    micro_per_estimated_unit: int = 2

    def __post_init__(self):
        for name, val in vars(self).items():
            if type(val) is not int or not 1 <= val <= 10_000_000:
                raise ValueError('invalid synthetic quota '+name)
        if self.department_queue > self.global_queue:
            raise ValueError('department queue exceeds global cap')
        if self.department_budget_micro > self.global_budget_micro:
            raise ValueError('department budget exceeds global cap')
        if self.lease_seconds > 3600 or self.max_attempts > 10:
            raise ValueError('unsupported lease/attempt policy')


def _answer(state, *, job=None, idempotent=False, count=None, reason=''):
    result = {
        'state': state,
        'request_id': job['request_id'] if job is not None else None,
        'variant_key': job['variant_key'] if job is not None else None,
        'hypothetical_estimate_micro': job['cost_micro'] if job is not None else None,
        'idempotent_replay': idempotent,
        'rate_window_dispatches': count,
        'reason': reason[:80],
        'model_invoked': False,
        'actual_cloud_cost_measured': False,
        'actual_tokens_billed': False,
        'authorization_granted': False,
        'summarization_authorized': False,
        'document_release_authorized': False,
        'search_index_authorized': False,
        'defender_verified_clean': False,
        'business_policy_approved': False,
        'azure_environment_verified': False,
        'real_document_input_processed': False,
        'document_state': 'PENDING_SCAN',
        'formal_st': '0/20',
        'release': 'NO_GO',
        'scope': 'SYNTHETIC_LOCAL_SCHEDULER_NO_EXTERNAL_EFFECTS',
    }
    return result


def _check_path(path):
    if not isinstance(path, (str, Path)):
        raise ValueError('database path required')
    p = Path(path)
    if not p.is_absolute() or not p.parent.is_dir() or p.name in ('', '.', '..'):
        raise ValueError('absolute database file in existing directory required')
    try:
        st = p.lstat()
    except FileNotFoundError:
        try:
            fd = os.open(p, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
            os.close(fd)
        except FileExistsError:
            pass
        st = p.lstat()
    if (not stat.S_ISREG(st.st_mode) or st.st_nlink != 1
            or (stat.S_IMODE(st.st_mode) & 0o077) != 0):
        raise ValueError('unsafe local SQLite file')
    return p


def _clock(now):
    return type(now) is int and 0 <= now < (1 << 53)


def _fingerprint(actor_id, variant, sha, classification, estimate):
    return hashlib.sha256(('T149\0'+actor_id+'\0'+variant.key+'\0'+sha+'\0'
                           +classification+'\0'+str(estimate)).encode()).hexdigest()


def _estimate(raw_len, variant, limits):
    # Planning only: one estimated input unit per four bytes and output per
    # four characters. This is NOT measured tokenization or billed cost.
    units = (raw_len + 3)//4 + (variant.limit+3)//4
    return units*limits.micro_per_estimated_unit


class OfflineSummaryScheduler:
    """SQLite metadata-only transactional queue. Single host; no distributed lease.

    SQLite BEGIN IMMEDIATE guards budget and dispatch reservations across local
    processes. Time is injected for reproducible tests and checked for rollback;
    it is NOT an authenticated service clock. External billing never happens.
    """

    def __init__(self, path, limits=None):
        self.path = _check_path(path)
        self.limits = limits if limits is not None else DryRunLimits()
        if not isinstance(self.limits, DryRunLimits):
            raise ValueError('explicit fixed quota contract required')
        with self._tx() as db:
            db.execute('''CREATE TABLE IF NOT EXISTS metadata (
                key TEXT PRIMARY KEY, value INTEGER NOT NULL)''')
            db.execute('''CREATE TABLE IF NOT EXISTS work (
                request_id TEXT PRIMARY KEY,
                fingerprint TEXT NOT NULL,
                actor_id TEXT NOT NULL,
                department INTEGER NOT NULL,
                variant_key TEXT NOT NULL,
                source_sha TEXT NOT NULL,
                classification TEXT NOT NULL,
                cost_micro INTEGER NOT NULL,
                status TEXT NOT NULL CHECK(status IN
                    ('QUEUED','LEASED','RETRY_WAIT','SIMULATED_DONE','SIMULATED_DLQ','CANCELLED')),
                attempts INTEGER NOT NULL,
                lease_token TEXT,
                lease_until INTEGER NOT NULL,
                retry_at INTEGER NOT NULL,
                created INTEGER NOT NULL,
                modified INTEGER NOT NULL)''')
            db.execute('''CREATE TABLE IF NOT EXISTS dispatches (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                at INTEGER NOT NULL,
                department INTEGER NOT NULL, request_id TEXT NOT NULL,
                FOREIGN KEY(request_id) REFERENCES work(request_id))''')
            db.execute('CREATE INDEX IF NOT EXISTS ix_work_state ON work(status,retry_at,created)')
            db.execute('CREATE INDEX IF NOT EXISTS ix_dispatch_at ON dispatches(at,department)')
            config = hashlib.sha256(repr(self.limits).encode()).hexdigest()
            db.execute('''CREATE TABLE IF NOT EXISTS config (
                id INTEGER PRIMARY KEY CHECK(id=1), fingerprint TEXT NOT NULL)''')
            row = db.execute('SELECT fingerprint FROM config WHERE id=1').fetchone()
            if row is None:
                db.execute('INSERT INTO config(id,fingerprint) VALUES(1,?)',(config,))
            elif row['fingerprint'] != config:
                raise ValueError('limits cannot change silently on restart')

    @contextmanager
    def _tx(self):
        _check_path(self.path)
        db = sqlite3.connect(str(self.path), isolation_level=None, timeout=5)
        db.row_factory = sqlite3.Row
        try:
            db.execute('PRAGMA busy_timeout=5000')
            db.execute('PRAGMA foreign_keys=ON')
            db.execute('PRAGMA trusted_schema=OFF')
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
    def _time(db, now):
        if not _clock(now):
            return False
        row = db.execute('SELECT value FROM metadata WHERE key=?',('last_clock',)).fetchone()
        if row is not None and now < row['value']:
            return False
        db.execute('INSERT INTO metadata(key,value) VALUES(?,?) ON CONFLICT(key) '
                   'DO UPDATE SET value=excluded.value',('last_clock',now))
        return True

    @staticmethod
    def _job(db, ident):
        return db.execute('SELECT * FROM work WHERE request_id=?',(ident,)).fetchone()

    @staticmethod
    def _counts(db, department):
        outstanding = db.execute('SELECT COUNT(*) AS n FROM work WHERE status IN (\'QUEUED\',\'LEASED\',\'RETRY_WAIT\')').fetchone()['n']
        dept_wait = db.execute('SELECT COUNT(*) AS n FROM work WHERE department=? AND status IN (\'QUEUED\',\'LEASED\',\'RETRY_WAIT\')',(department,)).fetchone()['n']
        allcost = db.execute('SELECT COALESCE(SUM(cost_micro),0) AS v FROM work WHERE status NOT IN (\'SIMULATED_DLQ\',\'CANCELLED\')').fetchone()['v']
        deptcost = db.execute('SELECT COALESCE(SUM(cost_micro),0) AS v FROM work WHERE department=? AND status NOT IN (\'SIMULATED_DLQ\',\'CANCELLED\')',(department,)).fetchone()['v']
        return outstanding,dept_wait,allcost,deptcost

    def submit(self, request_id, actor_id, variant, raw, *, pinned_sha256,
               now, classification='T141_DRAFT_INTERNAL', asserted_authority=None):
        # Outside DB tx is a deterministic synthetic input check; nothing stored
        # unless the T148 fingerprint, citation and scope review holds.
        if (type(request_id) is not str or not _ID.fullmatch(request_id)
            or type(actor_id) is not str or actor_slot(actor_id) is None
            or not isinstance(variant, Variant)
            or actor_slot(actor_id)[0] != variant.department_index
            or classification != 'T141_DRAFT_INTERNAL'
            or asserted_authority is not None):
            return _answer('HOLD_SCOPE_OR_IDENTITY')
        if type(raw) is not bytes or not isinstance(pinned_sha256,str) or not _HEX.fullmatch(pinned_sha256):
            return _answer('HOLD_SOURCE_INVALID')
        reviewed = generate_and_review(variant, raw, pinned_sha256=pinned_sha256)
        if reviewed['state'] != 'SYNTHETIC_REFERENCE_FIDELITY_HOLD':
            return _answer('HOLD_T148_QUALITY',reason=reviewed['state'])
        cost = _estimate(len(raw),variant,self.limits)
        identity = _fingerprint(actor_id,variant,pinned_sha256,classification,cost)
        with self._tx() as db:
            if not self._time(db,now):
                return _answer('HOLD_CLOCK_ROLLBACK')
            old = self._job(db,request_id)
            if old is not None:
                if not hmac.compare_digest(old['fingerprint'],identity):
                    return _answer('HOLD_IDEMPOTENCY_CONFLICT',job=old)
                return _answer('SIMULATED_REPLAY_UNATTESTED_HOLD',job=old,idempotent=True)
            n,dn,total,deptcost = self._counts(db,variant.department_index)
            if n >= self.limits.global_queue or dn >= self.limits.department_queue:
                return _answer('HOLD_BACKPRESSURE')
            if (total + cost > self.limits.global_budget_micro
                or deptcost + cost > self.limits.department_budget_micro):
                return _answer('HOLD_PROJECTED_BUDGET')
            db.execute('''INSERT INTO work(request_id,fingerprint,actor_id,department,
                variant_key,source_sha,classification,cost_micro,status,attempts,
                lease_token,lease_until,retry_at,created,modified)
                VALUES(?,?,?,?,?,?,?,?,'QUEUED',0,NULL,0,?,?,?)''',
                (request_id,identity,actor_id,variant.department_index,variant.key,
                 pinned_sha256,classification,cost,now,now,now))
            return _answer('SIMULATED_QUEUED_UNATTESTED_HOLD',job=self._job(db,request_id))

    def claim(self, *, now, fault=None):
        if fault not in (None, 'before_commit','after_commit'):
            return _answer('HOLD_UNSUPPORTED_FAULT'), None
        with self._tx() as db:
            if not self._time(db,now):
                return _answer('HOLD_CLOCK_ROLLBACK'), None
            # Retire exhausted due leases before selecting a different item.
            db.execute('''UPDATE work SET status='SIMULATED_DLQ',lease_token=NULL,
                lease_until=0,modified=? WHERE attempts >= ? AND
                ((status='LEASED' AND lease_until<=?) OR
                 (status='RETRY_WAIT' AND retry_at<=?) OR status='QUEUED')''',
                (now,self.limits.max_attempts,now,now))
            # At most one runnable head per synthetic department. Querying 14
            # bounded heads avoids loading millions of jobs into Python while
            # still allowing a capped department to yield to another one.
            heads = []
            for department in range(1, 15):
                item = db.execute('''SELECT * FROM work WHERE department=? AND
                    (status='QUEUED' OR (status='RETRY_WAIT' AND retry_at<=?)
                     OR (status='LEASED' AND lease_until<=?)) AND attempts < ?
                    ORDER BY created,request_id LIMIT 1''',
                    (department, now, now, self.limits.max_attempts)).fetchone()
                if item is not None:
                    heads.append(item)
            if not heads:
                return _answer('SIMULATED_IDLE_UNATTESTED_HOLD'), None
            heads.sort(key=lambda r:(r['created'],r['request_id']))
            minute_start=now-59
            glob = db.execute('SELECT COUNT(*) AS n FROM dispatches WHERE at>=?',(minute_start,)).fetchone()['n']
            if glob >= self.limits.global_dispatch_per_minute:
                return _answer('HOLD_GLOBAL_RATE_LIMIT',job=heads[0],count=glob), None
            dept_counts = {}
            for item in heads:
                dept_counts[item['department']] = db.execute(
                    'SELECT COUNT(*) AS n FROM dispatches WHERE at>=? AND department=?',
                    (minute_start,item['department'])).fetchone()['n']
            row = next((r for r in heads if
                        dept_counts[r['department']] < self.limits.department_dispatch_per_minute), None)
            if row is None:
                return _answer('HOLD_DEPARTMENT_RATE_LIMIT',job=heads[0],
                               count=dept_counts[heads[0]['department']]), None
            token=secrets.token_hex(24)
            db.execute('''UPDATE work SET status='LEASED',attempts=attempts+1,
                lease_token=?,lease_until=?,modified=? WHERE request_id=?''',
                (token,now+self.limits.lease_seconds,now,row['request_id']))
            db.execute('INSERT INTO dispatches(at,department,request_id) VALUES(?,?,?)',
                       (now,row['department'],row['request_id']))
            claimed=self._job(db,row['request_id'])
            if fault == 'before_commit':
                raise SimulatedCrash('synthetic crash before commit')
        ticket = {
            'request_id': claimed['request_id'], 'lease_token': token,
            'lease_until': claimed['lease_until'], 'attempts': claimed['attempts'],
            'source_sha256': claimed['source_sha'], 'variant_key': claimed['variant_key'],
        }
        if fault == 'after_commit':
            raise SimulatedCrash('synthetic crash after commit; lease unknown')
        return _answer('SIMULATED_LEASED_UNATTESTED_HOLD',job=claimed),ticket

    def _transition(self,ticket, *, now, outcome):
        if (type(ticket) is not dict or set(ticket) !=
                {'request_id','lease_token','lease_until','attempts','source_sha256','variant_key'}
            or any(type(ticket.get(k)) is not str for k in
                   ('request_id','lease_token','source_sha256','variant_key'))
            or type(ticket.get('attempts')) is not int
            or type(ticket.get('lease_until')) is not int):
            return _answer('HOLD_LEASE_TICKET')
        with self._tx() as db:
            if not self._time(db,now):
                return _answer('HOLD_CLOCK_ROLLBACK')
            row=self._job(db,ticket['request_id'])
            if row is None:
                return _answer('HOLD_UNKNOWN_JOB')
            if (row['status']!='LEASED' or row['lease_until']<=now
                or row['attempts'] != ticket['attempts']
                or row['lease_until'] != ticket['lease_until']
                or not hmac.compare_digest(row['lease_token'] or '',ticket['lease_token'])
                or not hmac.compare_digest(row['source_sha'],ticket['source_sha256'])
                or row['variant_key']!=ticket['variant_key']):
                return _answer('HOLD_STALE_OR_FORGED_LEASE',job=row)
            if outcome=='SIMULATE_ONLY':
                db.execute('''UPDATE work SET status='SIMULATED_DONE',lease_token=NULL,
                    lease_until=0,modified=? WHERE request_id=?''',(now,row['request_id']))
                return _answer('SIMULATED_DONE_UNATTESTED_HOLD',job=row)
            if outcome=='TRANSIENT_FAULT':
                if row['attempts']>=self.limits.max_attempts:
                    state='SIMULATED_DLQ';retry=0
                else:
                    state='RETRY_WAIT';retry=now+min(60,2**row['attempts'])
                db.execute('''UPDATE work SET status=?,lease_token=NULL,
                    lease_until=0,retry_at=?,modified=? WHERE request_id=?''',
                    (state,retry,now,row['request_id']))
                return _answer('SIMULATED_DLQ_HOLD' if state=='SIMULATED_DLQ'
                               else 'SIMULATED_RETRY_HOLD',job=row)
            return _answer('HOLD_FORBIDDEN_OUTCOME',job=row)

    def finish(self,ticket,*,now,claimed_authority=None):
        if claimed_authority is not None:
            return _answer('HOLD_FORGED_AUTHORITY')
        return self._transition(ticket,now=now,outcome='SIMULATE_ONLY')

    def fail(self,ticket,*,now):
        return self._transition(ticket,now=now,outcome='TRANSIENT_FAULT')

    def cancel(self,request_id,*,now):
        with self._tx() as db:
            if not self._time(db,now):return _answer('HOLD_CLOCK_ROLLBACK')
            row=self._job(db,request_id)
            if row is None:return _answer('HOLD_UNKNOWN_JOB')
            if row['status']=='LEASED':return _answer('HOLD_ACTIVE_LEASE',job=row)
            if row['status'] in _DONE:return _answer('HOLD_ALREADY_TERMINAL',job=row)
            db.execute('''UPDATE work SET status='CANCELLED',lease_token=NULL,
                lease_until=0,modified=? WHERE request_id=?''',(now,request_id))
            return _answer('SIMULATED_CANCELLED_HOLD',job=row)

    def status(self,request_id):
        with self._tx() as db:
            row=self._job(db,request_id)
            if row is None:return _answer('HOLD_UNKNOWN_JOB')
            ans=_answer('SIMULATED_STATUS_UNATTESTED_HOLD',job=row)
            ans['simulation_queue_status']=row['status']
            ans['attempts']=row['attempts']
            return ans

    def verify(self):
        """Recompute local metadata; checks consistency, not trusted provenance."""
        with self._tx() as db:
            if db.execute('PRAGMA integrity_check').fetchone()[0]!='ok':
                return _answer('HOLD_SQLITE_INTEGRITY')
            rows=db.execute('SELECT * FROM work ORDER BY request_id').fetchall()
            for row in rows:
                if (row['department'] not in range(1,15)
                    or actor_slot(row['actor_id']) is None
                    or actor_slot(row['actor_id'])[0]!=row['department']
                    or row['cost_micro']<=0
                    or not _HEX.fullmatch(row['source_sha'])
                    or not _HEX.fullmatch(row['fingerprint'])
                    or row['attempts']<0 or row['attempts']>self.limits.max_attempts
                    or (row['status']=='LEASED') != (row['lease_token'] is not None)):
                    return _answer('HOLD_LEDGER_METADATA_INTEGRITY')
            total=sum(row['cost_micro'] for row in rows if row['status'] not in ('SIMULATED_DLQ','CANCELLED'))
            if total>self.limits.global_budget_micro:
                return _answer('HOLD_LEDGER_BUDGET_INTEGRITY')
            for department in range(1,15):
                dept=sum(row['cost_micro'] for row in rows if row['department']==department and row['status'] not in ('SIMULATED_DLQ','CANCELLED'))
                if dept>self.limits.department_budget_micro:
                    return _answer('HOLD_LEDGER_BUDGET_INTEGRITY')
            answer=_answer('SIMULATED_ACCOUNTING_CONSISTENT_UNATTESTED_HOLD')
            answer['synthetic_jobs']=len(rows)
            answer['hypothetical_reserved_or_spent_micro']=total
            answer['inflight_simulations']=sum(r['status']=='LEASED' for r in rows)
            return answer


class SimulatedCrash(RuntimeError):
    """Only an injected local fault, not a process or host crash guarantee."""