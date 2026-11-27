"""T132: independently read Azure Blob scan-result tags, fail closed.

An Azure Blob index tag is NOT a tamper-proof Defender signature.  Even an
independently read matching tag is only corroborating evidence.  This module
cannot release, approve, mark scanned, copy, or index a document.

All T132 tests use mock Azure transports; no Azure resource was contacted.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
from email.utils import formatdate
import fcntl
import hashlib
import json
import os
import re
from pathlib import Path
import sqlite3
import stat
import time
from xml.etree import ElementTree as ET

from .azure_rest import AzureRest, ProtocolBlocked, Response, _ID, _SHA, _header
from .outbox_dispatch import _secure_file
from .scan_results import DurableScanResultInbox, _etag

RESULT_TAG = 'Malware scanning scan result'
TIME_TAG = 'Malware scanning scan time UTC'
TAG_VALUES = frozenset({'No threats found', 'Malicious', 'Error', 'Not scanned', 'Not Scanned'})
MAX_TAG_BODY = 16_384
API_VERSION = '2023-11-03'
_STATES = frozenset({'MATCHED_UNATTESTED', 'HOLD_CONFLICT', 'HOLD_INVALID_TIME',
                     'HOLD_NO_RESULT', 'HOLD_MALICIOUS', 'HOLD_SCAN_ERROR', 'HOLD_NOT_SCANNED'})


def parse_tag_xml(raw: bytes) -> dict:
    """Parse a small, closed XML vocabulary. Never parse DTD or entities."""
    if not isinstance(raw, bytes) or not 1 <= len(raw) <= MAX_TAG_BODY:
        raise ProtocolBlocked('T132_TAG_BODY_SIZE')
    trimmed = raw.lstrip()
    if trimmed.startswith(b'<?xml'):
        # Azure commonly prepends a normal XML version/encoding declaration.
        match = re.match(rb"^<\?xml version=['\"]1\.0['\"](?: encoding=['\"](?:UTF-8|utf-8)['\"])?\?>", trimmed)
        if not match:
            raise ProtocolBlocked('T132_TAG_XML_DIRECTIVE')
        trimmed = trimmed[match.end():]
    if b'<!' in trimmed.upper() or b'<?' in trimmed:
        raise ProtocolBlocked('T132_TAG_XML_DIRECTIVE')
    try:
        root = ET.fromstring(raw)
    except (ET.ParseError, ValueError, TypeError):
        raise ProtocolBlocked('T132_TAG_XML_MALFORMED') from None
    if root.tag != 'Tags' or len(root) != 1 or root[0].tag != 'TagSet' or len(root[0]) > 10:
        raise ProtocolBlocked('T132_TAG_SCHEMA')
    if root.attrib or root[0].attrib:
        raise ProtocolBlocked('T132_TAG_SCHEMA')
    tags = {}
    for el in root[0]:
        if el.tag != 'Tag' or el.attrib or len(el) != 2 or [x.tag for x in el] != ['Key','Value']:
            raise ProtocolBlocked('T132_TAG_SCHEMA')
        key, val = el[0].text, el[1].text
        if any(x.attrib or len(x) for x in el) or not isinstance(key, str) or not isinstance(val, str):
            raise ProtocolBlocked('T132_TAG_SCHEMA')
        if not 1 <= len(key) <= 128 or len(val) > 512 or key in tags:
            raise ProtocolBlocked('T132_TAG_DUPLICATE_OR_OVERSIZE')
        tags[key] = val
    return tags


def _tag_time(value: str) -> float:
    if not isinstance(value, str) or not 19 <= len(value) <= 48 or not value.endswith('Z'):
        raise ProtocolBlocked('T132_TAG_TIME_INVALID')
    try:
        dt = datetime.fromisoformat(value[:-1] + '+00:00')
        if dt.utcoffset().total_seconds() != 0:
            raise ValueError('offset')
        return dt.timestamp()
    except (ValueError, OverflowError):
        raise ProtocolBlocked('T132_TAG_TIME_INVALID') from None


class IndependentScanTagGate:
    """Same-case reconciliation of broker-event claim and independently read tags.

    Requires a separate authorized AzureRest identity in production. No claim
    of independent trust is made from an injected mock in an offline test.
    """
    def __init__(self, journal_path, *, inbox: DurableScanResultInbox,
                 rest: AzureRest, now=None):
        if not isinstance(inbox, DurableScanResultInbox) or not isinstance(rest, AzureRest):
            raise ProtocolBlocked('T132_DEPENDENCY_INVALID')
        self.inbox = inbox
        self.rest = rest
        self.now = now or time.time
        p = Path(journal_path)
        if (not p.is_absolute() or not p.parent.is_dir() or p.parent.is_symlink()
            or p.is_symlink() or p in (inbox.path, inbox.lock_path, inbox.dispatcher.path)):
            raise ProtocolBlocked('T132_JOURNAL_PATH_INVALID')
        self.path = p
        self.lock_path = p.with_name(p.name + '.lock')
        _secure_file(p)
        _secure_file(self.lock_path)
        with self._db() as db:
            db.execute('CREATE TABLE IF NOT EXISTS tag_review ('
                       'case_id TEXT PRIMARY KEY, event_sha TEXT NOT NULL, '
                       'tags_sha TEXT NOT NULL, blob_etag TEXT NOT NULL, '
                       'state TEXT NOT NULL, created_utc REAL NOT NULL)')

    @contextmanager
    def _db(self):
        if (not self.path.is_file() or self.path.is_symlink()
                or stat.S_IMODE(self.path.stat().st_mode) != 0o600):
            raise ProtocolBlocked('T132_JOURNAL_UNSAFE')
        try:
            db = sqlite3.connect(str(self.path), isolation_level=None, timeout=5)
            db.execute('PRAGMA journal_mode=DELETE')
            db.execute('PRAGMA synchronous=FULL')
        except sqlite3.Error:
            raise ProtocolBlocked('T132_JOURNAL_UNAVAILABLE') from None
        try:
            yield db
        finally:
            db.close()

    @contextmanager
    def _locked(self):
        try:
            fd = os.open(self.lock_path, os.O_RDWR | os.O_NOFOLLOW | getattr(os,'O_CLOEXEC',0))
        except OSError:
            raise ProtocolBlocked('T132_LOCK_UNAVAILABLE') from None
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode) or stat.S_IMODE(st.st_mode) != 0o600 or st.st_nlink != 1:
                raise ProtocolBlocked('T132_LOCK_UNSAFE')
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise ProtocolBlocked('T132_CONCURRENT_DENIED') from None
            yield
        finally:
            os.close(fd)

    @staticmethod
    def _result(state, reason=None):
        return {'state':state, 'reason':reason, 'independent_tag_correlated':state=='MATCHED_UNATTESTED',
                'publisher_attested':False, 'defender_verified_clean':False,
                'document_release_authorized':False, 'document_state':'PENDING_SCAN'}

    def _tags(self, doc):
        account, container, blob_id = doc['storageAccount'], doc['blobContainer'], doc['blobId']
        if any(not isinstance(x,str) or not _ID.fullmatch(x) for x in (account,container,blob_id)):
            raise ProtocolBlocked('T132_STORAGE_BINDING_INVALID')
        host = f'{account}.blob.core.windows.net'
        path = f'/{container}/{blob_id}?comp=tags'
        # AzureRest supplies scoped identity authorization; no SAS or arbitrary URL.
        response = self.rest.call('blob', host, 'GET', path,
                                  headers={'x-ms-version':API_VERSION,'x-ms-date':formatdate(usegmt=True)})
        if response.status != 200:
            raise ProtocolBlocked('T132_TAG_READ_NOT_SUCCESSFUL')
        return parse_tag_xml(response.body)

    def evaluate(self, case_id: str) -> dict:
        if not isinstance(case_id,str) or not _ID.fullmatch(case_id):
            raise ProtocolBlocked('T132_CASE_ID_INVALID')
        with self._locked():
            status = self.inbox.status(case_id)
            if status['state'] != 'SETTLED_EVIDENCE_UNATTESTED':
                return self._result('HOLD_INBOX_NOT_SETTLED')
            # Always revalidate the canonical T129 case, Cosmos document/outbox,
            # full original Blob source hash, and HEAD ETag before tag GET.
            doc, etag1 = self.inbox._binding(case_id)
            if doc.get('status') != 'PENDING_SCAN':
                raise ProtocolBlocked('T132_DOCUMENT_NOT_QUARANTINED')
            with self.inbox._db() as db:
                evidence = db.execute('SELECT event_sha,classification,state FROM inbox WHERE case_id=?',
                                      (case_id,)).fetchone()
            if (not evidence or evidence[1] != status['classification']
                or evidence[2] != status['state'] or not _SHA.fullmatch(evidence[0])):
                raise ProtocolBlocked('T132_INBOX_LEDGER_INVALID')
            event_sha, kind, _ = evidence
            tags = self._tags(doc)
            # Close the read-version race. HEAD can't by itself verify tag ownership;
            # T129 complete byte SHA-256 proof was required by _binding above.
            head2 = self.inbox.dispatcher.saga.blob._head(doc['blobId'])
            if not isinstance(head2, Response) or head2.status != 200:
                raise ProtocolBlocked('T132_BLOB_CHANGED_DURING_READ')
            etag2 = _header(head2.headers,'ETag')
            if not etag2 or _etag(etag1) != _etag(etag2):
                raise ProtocolBlocked('T132_BLOB_CHANGED_DURING_READ')
            result = tags.get(RESULT_TAG)
            tag_ts = tags.get(TIME_TAG)
            if result is None or tag_ts is None:
                decision = 'HOLD_NO_RESULT'
            elif result not in TAG_VALUES:
                decision = 'HOLD_NO_RESULT'
            else:
                try:
                    observed_time = _tag_time(tag_ts)
                    current = self.now()
                    if type(current) not in (int,float) or not current-86400 <= observed_time <= current+120:
                        raise ProtocolBlocked('T132_TAG_TIME_INVALID')
                except ProtocolBlocked:
                    decision = 'HOLD_INVALID_TIME'
                else:
                    if kind == 'NO_THREATS_CANDIDATE' and result == 'No threats found':
                        decision = 'MATCHED_UNATTESTED'
                    elif result == 'Malicious' or kind == 'MALICIOUS_CANDIDATE':
                        decision = 'HOLD_MALICIOUS'
                    elif result.lower() == 'not scanned' or kind == 'NOT_SCANNED_CANDIDATE':
                        decision = 'HOLD_NOT_SCANNED'
                    elif result == 'Error' or kind == 'SCAN_ERROR_CANDIDATE':
                        decision = 'HOLD_SCAN_ERROR'
                    else:
                        decision = 'HOLD_CONFLICT'
            fingerprint = hashlib.sha256(json.dumps(tags,sort_keys=True,separators=(',',':')).encode()).hexdigest()
            with self._db() as db:
                prior = db.execute('SELECT event_sha,tags_sha,blob_etag,state FROM tag_review WHERE case_id=?',(case_id,)).fetchone()
                expected = (event_sha, fingerprint, _etag(etag1), decision)
                if prior:
                    if prior != expected:
                        raise ProtocolBlocked('T132_EVIDENCE_CONFLICT_NO_OVERWRITE')
                    return self._result(decision,'IDENTICAL_OBSERVATION_ALREADY_RECORDED')
                try:
                    db.execute('BEGIN IMMEDIATE')
                    db.execute('INSERT INTO tag_review VALUES (?,?,?,?,?,?)',
                               (case_id,*expected,self.now()))
                    db.commit()
                except sqlite3.Error:
                    db.rollback()
                    raise ProtocolBlocked('T132_JOURNAL_WRITE_FAILED') from None
            return self._result(decision)

    def status(self, case_id):
        if not isinstance(case_id,str) or not _ID.fullmatch(case_id):
            raise ProtocolBlocked('T132_CASE_ID_INVALID')
        with self._db() as db:
            row = db.execute('SELECT event_sha,tags_sha,blob_etag,state FROM tag_review WHERE case_id=?',(case_id,)).fetchone()
        if not row:
            return self._result('NO_INDEPENDENT_TAG_EVIDENCE')
        a,b,c,state=row
        if not _SHA.fullmatch(a) or not _SHA.fullmatch(b) or not isinstance(c,str) or state not in _STATES:
            raise ProtocolBlocked('T132_JOURNAL_TAMPERED')
        return self._result(state)
