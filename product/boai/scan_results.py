"""T131: offline-only, fail-closed Defender scan-result evidence *candidate* inbox.

The Event Grid JSON body and expected topic do NOT authenticate a Defender
publisher. A matching benign result can NEVER clear or release a document here.
Only an Azure identity-authenticated Service Bus connection (not validated in
these tests) and a separate independently trusted attestation chain can do so.
The local journal is a single-host reference, not a distributed coordinator.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import time
from urllib.parse import urlsplit

from .azure_rest import ProtocolBlocked, Response, ServiceBusRest, _ID, _SHA, _header, _strict_json
from .outbox_dispatch import DurableOutboxDispatcher, _secure_file

_UUID = re.compile(r'^[a-fA-F0-9]{8}-[a-fA-F0-9]{4}-[a-fA-F0-9]{4}-[a-fA-F0-9]{4}-[a-fA-F0-9]{12}$')
_ETAG_EVENT = re.compile(r'^\"?(?:0x)?[a-fA-F0-9]{8,64}\"?$')
_TOPIC = re.compile(r'^/subscriptions/[a-fA-F0-9-]{36}/resourceGroups/[A-Za-z0-9_.()-]{1,90}/providers/Microsoft\.EventGrid/topics/[A-Za-z0-9-]{3,64}$')
_STATES = frozenset({'EVIDENCE_SAVED', 'SETTLEMENT_INTENT', 'SETTLED_EVIDENCE_UNATTESTED'})
_KINDS = frozenset({'NO_THREATS_CANDIDATE','MALICIOUS_CANDIDATE','NOT_SCANNED_CANDIDATE','SCAN_ERROR_CANDIDATE'})


def _utc(value: str) -> float:
    if not isinstance(value, str) or len(value)>48 or not value.endswith('Z'):
        raise ProtocolBlocked('SCAN_TIME_INVALID')
    try:
        t=datetime.fromisoformat(value[:-1]+'+00:00')
        if t.utcoffset().total_seconds()!=0:
            raise ValueError('non-UTC')
        return t.timestamp()
    except (ValueError, OverflowError):
        raise ProtocolBlocked('SCAN_TIME_INVALID') from None


def _etag(value: str) -> str:
    if not isinstance(value,str) or not _ETAG_EVENT.fullmatch(value):
        raise ProtocolBlocked('SCAN_ETAG_INVALID')
    return value.strip('"').lower()


def classify_event(raw: bytes, *, expected_topic: str, binding: dict,
                   trusted_blob_etag: str, now: float) -> dict:
    """Parse Defender Event Grid *claims*; never attest publisher or clearance."""
    if not isinstance(raw, bytes) or len(raw)>64_000:
        raise ProtocolBlocked('SCAN_EVENT_TOO_LARGE')
    obj=_strict_json(raw, maximum=64_000)
    if isinstance(obj,list):
        if len(obj)!=1:
            raise ProtocolBlocked('SCAN_EVENT_BATCH_UNSUPPORTED')
        obj=obj[0]
    if not isinstance(obj,dict):
        raise ProtocolBlocked('SCAN_EVENT_OBJECT_REQUIRED')
    if obj.get('eventType')!='Microsoft.Security.MalwareScanningResult':
        raise ProtocolBlocked('SCAN_EVENT_TYPE_MISMATCH')
    if obj.get('dataVersion')!='1.0' or obj.get('metadataVersion')!='1':
        raise ProtocolBlocked('SCAN_SCHEMA_UNKNOWN')
    if obj.get('topic')!=expected_topic:
        raise ProtocolBlocked('SCAN_TOPIC_MISMATCH')
    event_id=obj.get('id')
    if not isinstance(event_id,str) or not _UUID.fullmatch(event_id):
        raise ProtocolBlocked('SCAN_EVENT_ID_INVALID')
    data=obj.get('data')
    if not isinstance(data,dict):
        raise ProtocolBlocked('SCAN_EVENT_DATA_INVALID')
    if not isinstance(data.get('correlationId'),str) or len(data['correlationId'])>128:
        raise ProtocolBlocked('SCAN_CORRELATION_INVALID')
    account=binding['storageAccount']; container=binding['blobContainer']; blob_id=binding['blobId']
    subject=f'storageAccounts/{account}/containers/{container}/blobs/{blob_id}'
    uri=f'https://{account}.blob.core.windows.net/{container}/{blob_id}'
    if obj.get('subject')!=subject or data.get('blobUri')!=uri:
        raise ProtocolBlocked('SCAN_BLOB_IDENTITY_MISMATCH')
    if _etag(data.get('eTag'))!=_etag(trusted_blob_etag):
        raise ProtocolBlocked('SCAN_BLOB_VERSION_MISMATCH')
    completed=_utc(data.get('scanFinishedTimeUtc'))
    event_time=_utc(obj.get('eventTime'))
    if type(now) not in (int,float) or not 0<=event_time-completed<=300 or event_time>now+120 or completed<now-86400:
        raise ProtocolBlocked('SCAN_EVENT_TIME_UNTRUSTED')
    kind=data.get('scanResultType')
    if kind=='No threats found':
        classification='NO_THREATS_CANDIDATE'
    elif kind=='Malicious':
        classification='MALICIOUS_CANDIDATE'
    elif kind=='Not Scanned':
        classification='NOT_SCANNED_CANDIDATE'
    elif kind=='Error':
        classification='SCAN_ERROR_CANDIDATE'
    else:
        raise ProtocolBlocked('SCAN_RESULT_UNKNOWN')
    details=data.get('scanResultDetails')
    if not isinstance(details,dict):
        raise ProtocolBlocked('SCAN_RESULT_DETAILS_MISSING')
    names=details.get('malwareNamesFound',[])
    if not isinstance(names,list) or len(names)>100 or any(not isinstance(x,str) or len(x)>150 for x in names):
        raise ProtocolBlocked('SCAN_MALWARE_NAMES_INVALID')
    if classification=='NO_THREATS_CANDIDATE' and names:
        raise ProtocolBlocked('SCAN_CONTRADICTORY_CLEAN_RESULT')
    source_hash=details.get('sha256')
    if classification in ('NO_THREATS_CANDIDATE','MALICIOUS_CANDIDATE'):
        if not isinstance(source_hash,str) or not _SHA.fullmatch(source_hash.lower()) or source_hash.lower()!=binding['contentSha256']:
            raise ProtocolBlocked('SCAN_SOURCE_HASH_MISMATCH')
    elif source_hash is not None:
        if not isinstance(source_hash,str) or not _SHA.fullmatch(source_hash.lower()) or source_hash.lower()!=binding['contentSha256']:
            raise ProtocolBlocked('SCAN_SOURCE_HASH_MISMATCH')
    if classification=='NOT_SCANNED_CANDIDATE' and not isinstance(details.get('notScannedReason'),str):
        raise ProtocolBlocked('SCAN_NOT_SCANNED_REASON_MISSING')
    # Metadata by itself is only a claim. No document state changes are authorized.
    return {'event_id':event_id.lower(),'classification':classification,
            'event_time':event_time,'content_sha256':binding['contentSha256'],
            'document_id':binding['id'],'publisher_attested':False,
            'scan_clean':False,'document_release_authorized':False}


class DurableScanResultInbox:
    """One host: durably preserve candidate, then optionally Complete Peek-Lock.

    A lost DELETE acknowledgement is an irreversible no-auto-retry barrier.
    Duplicate events and any contradictory evidence require operator review.
    """

    def __init__(self, journal_path, *, dispatcher: DurableOutboxDispatcher,
                 bus: ServiceBusRest, expected_topic: str, now=None):
        if not isinstance(dispatcher,DurableOutboxDispatcher) or not isinstance(bus,ServiceBusRest):
            raise ProtocolBlocked('SCAN_DEPENDENCY_INVALID')
        if bus.path!='/scan-results/messages':
            raise ProtocolBlocked('SCAN_QUEUE_UNAPPROVED')
        if not isinstance(expected_topic,str) or not _TOPIC.fullmatch(expected_topic):
            raise ProtocolBlocked('SCAN_TOPIC_CONFIG_INVALID')
        self.dispatcher=dispatcher;self.bus=bus;self.expected_topic=expected_topic
        self.now=now or time.time
        p=Path(journal_path)
        if not p.is_absolute() or not p.parent.is_dir() or p.parent.is_symlink() or p.is_symlink() or p in (dispatcher.path, dispatcher.lock_path):
            raise ProtocolBlocked('SCAN_JOURNAL_PATH_UNSAFE')
        self.path=p;self.lock_path=p.with_name(p.name+'.lock')
        _secure_file(p);_secure_file(self.lock_path)
        with self._db() as db:
            db.execute('CREATE TABLE IF NOT EXISTS inbox (event_id TEXT PRIMARY KEY, '
                       'case_id TEXT NOT NULL UNIQUE, message_id TEXT NOT NULL UNIQUE, '
                       'event_sha TEXT NOT NULL, classification TEXT NOT NULL, '
                       'state TEXT NOT NULL, revision INTEGER NOT NULL)')

    @contextmanager
    def _db(self):
        if not self.path.is_file() or self.path.is_symlink() or stat.S_IMODE(self.path.stat().st_mode)!=0o600:
            raise ProtocolBlocked('SCAN_JOURNAL_UNSAFE')
        try:
            db=sqlite3.connect(str(self.path),isolation_level=None,timeout=5)
            db.execute('PRAGMA journal_mode=DELETE');db.execute('PRAGMA synchronous=FULL')
        except sqlite3.Error:
            raise ProtocolBlocked('SCAN_JOURNAL_UNAVAILABLE') from None
        try: yield db
        finally: db.close()

    @contextmanager
    def _locked(self):
        try: fd=os.open(self.lock_path,os.O_RDWR|os.O_NOFOLLOW|getattr(os,'O_CLOEXEC',0))
        except OSError: raise ProtocolBlocked('SCAN_LOCK_UNAVAILABLE') from None
        try:
            s=os.fstat(fd)
            if not stat.S_ISREG(s.st_mode) or stat.S_IMODE(s.st_mode)!=0o600 or s.st_nlink!=1:
                raise ProtocolBlocked('SCAN_LOCK_UNSAFE')
            try: fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError: raise ProtocolBlocked('SCAN_CONCURRENT_RUN_DENIED') from None
            yield
        finally: os.close(fd)

    def _binding(self, case_id):
        if not isinstance(case_id,str) or not _ID.fullmatch(case_id):
            raise ProtocolBlocked('SCAN_CASE_ID_INVALID')
        d=self.dispatcher
        with d._locked(),d._db() as db:
            source,binding,state,_=d._row(db,case_id)
            if state!='DISPATCHED_VERIFIED':
                raise ProtocolBlocked('SCAN_DISPATCH_NOT_VERIFIED')
            doc,out=d._read_pair(binding)
            if doc.get('status')!='PENDING_SCAN' or out.get('status')!='DISPATCHED' or not d._confirmed_remote_marker(out,case_id,binding):
                raise ProtocolBlocked('SCAN_REMOTE_DISPATCH_INVALID')
            origin=d.saga.verified_binding(source) # includes source bytes readback
            if (origin['plan']['source_sha256']!=doc['contentSha256'] or origin['plan']['blob_id']!=doc['blobId']):
                raise ProtocolBlocked('SCAN_SOURCE_BINDING_CHANGED')
            head=d.saga.blob._head(doc['blobId'])
            if not isinstance(head,Response):
                raise ProtocolBlocked('SCAN_BLOB_HEAD_UNVERIFIABLE')
            etag=_header(head.headers,'ETag')
            if head.status!=200 or not etag:
                raise ProtocolBlocked('SCAN_BLOB_HEAD_UNVERIFIABLE')
            return doc,etag

    def _peek(self):
        r=self.bus.rest.call('servicebus',self.bus.host,'POST',self.bus.path+'/head',
                             headers={'Content-Length':'0'},body=b'')
        if r.status==204:
            if r.body:
                raise ProtocolBlocked('SCAN_EMPTY_QUEUE_RESPONSE_INVALID')
            return None
        if r.status!=201:
            raise ProtocolBlocked('SCAN_PEEK_STATUS_INVALID')
        raw=_header(r.headers,'BrokerProperties')
        if not isinstance(raw,str) or len(raw)>4096:
            raise ProtocolBlocked('SCAN_BROKER_METADATA_MISSING')
        bp=_strict_json(raw.encode('utf-8'),maximum=4096)
        if not isinstance(bp,dict):
            raise ProtocolBlocked('SCAN_BROKER_METADATA_INVALID')
        message_id=bp.get('MessageId');lock_token=bp.get('LockToken')
        if any(not isinstance(x,str) or not _ID.fullmatch(x) for x in (message_id,lock_token)):
            raise ProtocolBlocked('SCAN_LOCK_TOKEN_INVALID')
        delivery=bp.get('DeliveryCount')
        if type(delivery) is not int or not 1<=delivery<=10:
            raise ProtocolBlocked('SCAN_DELIVERY_COUNT_INVALID')
        until=bp.get('LockedUntilUtc')
        try:
            expiry=parsedate_to_datetime(until)
            if expiry is None or expiry.utcoffset() is None or expiry.timestamp()<self.now()+5:
                raise ValueError('expired')
        except (ValueError,TypeError,OverflowError):
            raise ProtocolBlocked('SCAN_LOCK_EXPIRED') from None
        if len(r.body)>64_000:
            raise ProtocolBlocked('SCAN_EVENT_TOO_LARGE')
        return {'message_id':message_id,'lock_token':lock_token,'raw':r.body}

    @staticmethod
    def _result(state,*,classification=None,reason=None):
        return {'state':state,'classification':classification,'reason':reason,
                'scan_clean':False,'document_release_authorized':False,
                'publisher_attested':False,'automatic_dlq_redrive':False}

    def receive_once(self, case_id):
        """At most one Complete attempt for one immutable event and case."""
        with self._locked():
            doc,blob_etag=self._binding(case_id)
            locked=self._peek()
            if locked is None:
                return self._result('NO_MESSAGE')
            raw=locked['raw'];sha=hashlib.sha256(raw).hexdigest()
            try:
                parsed=classify_event(raw,expected_topic=self.expected_topic,binding=doc,
                                      trusted_blob_etag=blob_etag,now=self.now())
            except ProtocolBlocked as exc:
                return self._result('INVALID_EVENT_REVIEW_NO_SETTLEMENT',reason=str(exc))
            with self._db() as db:
                row=db.execute('SELECT case_id,message_id,event_sha,classification,state FROM inbox WHERE event_id=?',
                               (parsed['event_id'],)).fetchone()
                if row:
                    if row[:4]!=(case_id,locked['message_id'],sha,parsed['classification']):
                        return self._result('CONFLICTING_EVENT_REVIEW_NO_SETTLEMENT')
                    return self._result('DUPLICATE_EVENT_NO_AUTO_SETTLEMENT',classification=row[3])
                if db.execute('SELECT 1 FROM inbox WHERE case_id=? OR message_id=?',
                              (case_id,locked['message_id'])).fetchone():
                    return self._result('CONFLICTING_CASE_OR_MESSAGE_REVIEW_NO_SETTLEMENT')
                try:
                    db.execute('BEGIN IMMEDIATE')
                    db.execute('INSERT INTO inbox VALUES (?,?,?,?,?,?,0)',
                               (parsed['event_id'],case_id,locked['message_id'],sha,parsed['classification'],'EVIDENCE_SAVED'))
                    db.commit()
                except sqlite3.Error:
                    db.rollback()
                    raise ProtocolBlocked('SCAN_EVIDENCE_PERSIST_FAILED') from None
                # Journal the intent BEFORE the externally visible DELETE.
                db.execute('BEGIN IMMEDIATE')
                changed=db.execute('UPDATE inbox SET state=?,revision=revision+1 WHERE event_id=? AND state=?',
                                   ('SETTLEMENT_INTENT',parsed['event_id'],'EVIDENCE_SAVED'))
                if changed.rowcount!=1:
                    db.rollback();raise ProtocolBlocked('SCAN_SETTLEMENT_INTENT_FAILED')
                db.commit()
                try:
                    ack=self.bus.complete({'message_id':locked['message_id'],'lock_token':locked['lock_token']})
                    if not isinstance(ack,Response) or ack.status!=200:
                        return self._result('SETTLEMENT_UNKNOWN_NO_AUTO_RETRY',classification=parsed['classification'])
                except ProtocolBlocked:
                    return self._result('SETTLEMENT_UNKNOWN_NO_AUTO_RETRY',classification=parsed['classification'])
                db.execute('BEGIN IMMEDIATE')
                changed=db.execute('UPDATE inbox SET state=?,revision=revision+1 WHERE event_id=? AND state=?',
                                   ('SETTLED_EVIDENCE_UNATTESTED',parsed['event_id'],'SETTLEMENT_INTENT'))
                if changed.rowcount!=1:
                    db.rollback();raise ProtocolBlocked('SCAN_SETTLEMENT_JOURNAL_CONFLICT')
                db.commit()
                return self._result('EVIDENCE_SAVED_BROKER_SETTLED_UNATTESTED',classification=parsed['classification'])

    def status(self, case_id):
        if not isinstance(case_id,str) or not _ID.fullmatch(case_id):
            raise ProtocolBlocked('SCAN_CASE_ID_INVALID')
        with self._db() as db:
            row=db.execute('SELECT classification,state,event_sha,revision FROM inbox WHERE case_id=?',(case_id,)).fetchone()
            if row is None:
                return self._result('NO_SAVED_EVIDENCE')
            classification,state,digest,revision=row
            if classification not in _KINDS or state not in _STATES or not _SHA.fullmatch(digest):
                raise ProtocolBlocked('SCAN_JOURNAL_TAMPERED')
            return dict(self._result(state,classification=classification),revision=revision)
