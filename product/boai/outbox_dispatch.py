"""T130 stdlib-only, no-network-verified Service Bus outbox dispatch protocol.

This is intentionally fail-closed. A persisted send intent permits at most one
broker POST for that case, even after a lost response or process restart. A
confirmed broker acknowledgement is still NOT consumer delivery. The outbox
is only marked DISPATCHED after a separate Cosmos ETag compare-and-swap.

No live Azure, production credentials, multi-host lease, Defender scan approval,
DLQ retrieval, downstream message settlement or T118 product integration.
"""
from __future__ import annotations
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat

from .azure_rest import (CosmosRest, ProtocolBlocked, ServiceBusRest, Response,
                         _ID, _ETAG, _json_bytes)
from .intake_saga import DurableIntakeSaga

STATES = frozenset({'REGISTERED', 'SEND_INTENT', 'BROKER_ACK', 'CAS_INTENT',
                    'DISPATCHED_VERIFIED', 'REVIEW_REQUIRED'})
_BIND_FIELDS = ('id', 'partitionKey', 'recordType', 'contentSha256', 'blobId',
                'blobSize', 'uploadId', 'storageAccount', 'blobContainer')
_ALLOWED_DOC_STATES = frozenset({'PENDING_SCAN', 'SCAN_APPROVED', 'SCAN_REJECTED'})


def _canonical(value):
    try:
        return json.dumps(value, sort_keys=True, separators=(',', ':'),
                          ensure_ascii=True, allow_nan=False)
    except (ValueError, TypeError):
        raise ProtocolBlocked('DISPATCH_BINDING_INVALID') from None


def _secure_file(path):
    if not hasattr(os, 'O_NOFOLLOW'):
        raise ProtocolBlocked('DISPATCH_SECURE_OPEN_UNAVAILABLE')
    flags = os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    try:
        fd = os.open(path, flags, 0o600)
    except FileExistsError:
        try:
            st = path.lstat()
        except OSError:
            raise ProtocolBlocked('DISPATCH_FILE_UNSAFE') from None
        if not stat.S_ISREG(st.st_mode) or stat.S_IMODE(st.st_mode) != 0o600 or st.st_nlink != 1:
            raise ProtocolBlocked('DISPATCH_FILE_UNSAFE')
    except OSError:
        raise ProtocolBlocked('DISPATCH_FILE_UNSAFE') from None
    else:
        os.close(fd)


class DurableOutboxDispatcher:
    """Single-host journal with explicit no-retry after any uncertain write.

    This does NOT use Cosmos change feed, it is a per-case reference protocol.
    One local case owns one persisted outbox identity and one Service Bus ID.
    Real multi-instance distributed fencing is future work.
    """

    def __init__(self, journal_path, *, saga: DurableIntakeSaga,
                 cosmos: CosmosRest, bus: ServiceBusRest):
        if not isinstance(saga, DurableIntakeSaga) or not isinstance(cosmos, CosmosRest) or not isinstance(bus, ServiceBusRest):
            raise ProtocolBlocked('DISPATCH_DEPENDENCY_INVALID')
        if saga.cosmos.host != cosmos.host or saga.cosmos.path != cosmos.path:
            raise ProtocolBlocked('DISPATCH_COSMOS_TARGET_MISMATCH')
        if not bus.path.endswith('/document-jobs/messages'):
            raise ProtocolBlocked('DISPATCH_UNAPPROVED_QUEUE')
        self.saga, self.cosmos, self.bus = saga, cosmos, bus
        p = Path(journal_path)
        if (not p.name or not p.parent.is_dir() or p.parent.is_symlink()
                or p.is_symlink() or not p.is_absolute()):
            raise ProtocolBlocked('DISPATCH_JOURNAL_PATH_UNSAFE')
        if p == saga.path or p == saga.lock_path:
            raise ProtocolBlocked('DISPATCH_JOURNAL_PATH_COLLISION')
        self.path = p
        self.lock_path = p.with_name(p.name + '.lock')
        _secure_file(p)
        _secure_file(self.lock_path)
        with self._db() as db:
            db.execute('CREATE TABLE IF NOT EXISTS attempts ('
                       'case_id TEXT PRIMARY KEY, source_case TEXT NOT NULL, '
                       'binding TEXT NOT NULL, fingerprint TEXT NOT NULL, '
                       'state TEXT NOT NULL, revision INTEGER NOT NULL)')
            db.execute('CREATE UNIQUE INDEX IF NOT EXISTS unique_source_case ON attempts(source_case)')
            db.execute('CREATE TABLE IF NOT EXISTS claims ('
                       'outbox_key TEXT PRIMARY KEY, case_id TEXT NOT NULL)')

    @contextmanager
    def _db(self):
        if not self.path.is_file() or self.path.is_symlink() or stat.S_IMODE(self.path.stat().st_mode) != 0o600:
            raise ProtocolBlocked('DISPATCH_JOURNAL_UNSAFE')
        try:
            db = sqlite3.connect(str(self.path), timeout=5, isolation_level=None)
            db.execute('PRAGMA synchronous=FULL')
            db.execute('PRAGMA journal_mode=DELETE')
        except sqlite3.Error:
            raise ProtocolBlocked('DISPATCH_JOURNAL_UNAVAILABLE') from None
        try:
            yield db
        finally:
            db.close()

    @contextmanager
    def _locked(self):
        try:
            fd = os.open(self.lock_path, os.O_RDWR | os.O_NOFOLLOW | getattr(os, 'O_CLOEXEC', 0))
        except OSError:
            raise ProtocolBlocked('DISPATCH_LOCK_UNAVAILABLE') from None
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode) or stat.S_IMODE(st.st_mode) != 0o600 or st.st_nlink != 1:
                raise ProtocolBlocked('DISPATCH_LOCK_UNSAFE')
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise ProtocolBlocked('DISPATCH_CONCURRENT_RUN_DENIED') from None
            yield
        finally:
            os.close(fd)

    @staticmethod
    def _case_id(value):
        if not isinstance(value, str) or not _ID.fullmatch(value):
            raise ProtocolBlocked('DISPATCH_CASE_ID_INVALID')
        return value

    @staticmethod
    def _binding_from_saga(value):
        if not isinstance(value, dict) or any(k not in value for k in ('partition_key','document','outbox','plan')):
            raise ProtocolBlocked('DISPATCH_SOURCE_BINDING_INVALID')
        doc, event = value['document'], value['outbox']
        CosmosRest._document_outbox_inputs(value['partition_key'], doc, event)
        if doc.get('status') != 'PENDING_SCAN' or event.get('status') != 'PENDING_DISPATCH':
            raise ProtocolBlocked('DISPATCH_SCAN_GATE_BYPASS')
        if not isinstance(value['plan'], dict) or event.get('contentSha256') != value['plan'].get('source_sha256'):
            raise ProtocolBlocked('DISPATCH_SOURCE_HASH_MISMATCH')
        return {'partition_key':value['partition_key'], 'document':doc, 'outbox':event,
                'blob_id':value['plan']['blob_id'], 'source_sha256':value['plan']['source_sha256']}

    def register(self, case_id, source_case_id):
        self._case_id(case_id)
        self._case_id(source_case_id)
        # An established case cannot silently switch to a different source ID.
        # The under-lock transaction below independently rechecks the binding.
        with self._db() as check_db:
            existing_source = check_db.execute(
                'SELECT source_case FROM attempts WHERE case_id=?', (case_id,)).fetchone()
            if existing_source and existing_source[0] != source_case_id:
                raise ProtocolBlocked('DISPATCH_CASE_REBIND_DENIED')
        # Verify T129 before reserving the dispatch identity, including Blob bytes.
        origin = self._binding_from_saga(self.saga.verified_binding(source_case_id))
        data = _canonical(origin)
        fingerprint = hashlib.sha256(data.encode('ascii')).hexdigest()
        key = f'{self.cosmos.host}{self.cosmos.path}/{origin["partition_key"]}/{origin["outbox"]["id"]}'
        with self._locked(), self._db() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT source_case, fingerprint, state FROM attempts WHERE case_id=?', (case_id,)).fetchone()
            if row:
                if row[0] != source_case_id or row[1] != fingerprint:
                    db.rollback()
                    raise ProtocolBlocked('DISPATCH_CASE_REBIND_DENIED')
                db.commit()
                return {'case_id':case_id,'state':row[2], 'new':False}
            try:
                db.execute('INSERT INTO claims VALUES (?,?)', (key,case_id))
                db.execute('INSERT INTO attempts VALUES (?,?,?,?,?,0)',
                           (case_id,source_case_id,data,fingerprint,'REGISTERED'))
            except sqlite3.IntegrityError:
                db.rollback()
                raise ProtocolBlocked('DISPATCH_IDENTITY_ALREADY_CLAIMED') from None
            db.commit()
        return {'case_id':case_id,'state':'REGISTERED','new':True}

    @classmethod
    def _row(cls, db, case_id):
        cls._case_id(case_id)
        row = db.execute('SELECT source_case,binding,fingerprint,state,revision '
                         'FROM attempts WHERE case_id=?',(case_id,)).fetchone()
        if not row:
            raise ProtocolBlocked('DISPATCH_CASE_UNKNOWN')
        source_case, raw, fingerprint, state, revision = row
        if state not in STATES or hashlib.sha256(raw.encode('ascii')).hexdigest() != fingerprint:
            raise ProtocolBlocked('DISPATCH_JOURNAL_TAMPERED')
        try:
            binding = json.loads(raw)
        except ValueError:
            raise ProtocolBlocked('DISPATCH_JOURNAL_TAMPERED') from None
        return source_case,binding,state,revision

    @staticmethod
    def _move(db, case_id, old, new):
        if old not in STATES or new not in STATES:
            raise ProtocolBlocked('DISPATCH_STATE_INVALID')
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('UPDATE attempts SET state=?, revision=revision+1 WHERE case_id=? AND state=?',
                         (new,case_id,old))
        if row.rowcount != 1:
            db.rollback()
            raise ProtocolBlocked('DISPATCH_STATE_CHANGED')
        db.commit()

    def status(self, case_id):
        with self._db() as db:
            _,_,state,rev = self._row(db,case_id)
        return {'case_id':case_id,'state':state,'revision':rev,
                'servicebus_consumed':False,'scan_clean':False,'azure_live_tested':False}

    @staticmethod
    def _match(expected, actual):
        if not isinstance(actual, dict):
            raise ProtocolBlocked('DISPATCH_COSMOS_RECORD_INVALID')
        for field in _BIND_FIELDS:
            if type(actual.get(field)) is not type(expected.get(field)) or actual.get(field)!=expected.get(field):
                raise ProtocolBlocked('DISPATCH_COSMOS_BINDING_MISMATCH')

    def _read_pair(self,binding):
        pk=binding['partition_key']
        expected_doc, expected_event=binding['document'],binding['outbox']
        doc=self.cosmos.get_optional_metadata(partition_key=pk, doc_id=expected_doc['id'])
        event=self.cosmos.get_optional_metadata(partition_key=pk, doc_id=expected_event['id'])
        if doc is None or event is None:
            raise ProtocolBlocked('DISPATCH_COSMOS_PAIR_NOT_VISIBLE')
        self._match(expected_doc,doc)
        self._match(expected_event,event)
        if doc.get('status') not in _ALLOWED_DOC_STATES:
            raise ProtocolBlocked('DISPATCH_DOCUMENT_STATUS_UNKNOWN')
        if event.get('eventType')!='SCAN_REQUESTED' or event.get('documentId')!=doc['id']:
            raise ProtocolBlocked('DISPATCH_OUTBOX_EVENT_MISMATCH')
        if event.get('status') not in ('PENDING_DISPATCH','DISPATCHED'):
            raise ProtocolBlocked('DISPATCH_OUTBOX_STATUS_UNKNOWN')
        if event.get('status')=='DISPATCHED':
            if event.get('dispatchedMessageId')!=expected_event['id'] or event.get('dispatcherCaseId') is None:
                raise ProtocolBlocked('DISPATCH_OUTBOX_MARKER_UNVERIFIED')
        return doc,event

    def _event_payload(self,binding):
        e=binding['outbox']
        return {'schemaVersion':1,'eventType':'SCAN_REQUESTED','messageId':e['id'],
                'outboxId':e['id'],'documentId':binding['document']['id'],
                'partitionKey':binding['partition_key'],
                'contentSha256':binding['source_sha256'],'blobId':binding['blob_id']}

    def _confirmed_remote_marker(self,event,case_id,binding):
        return (event.get('status')=='DISPATCHED' and
                event.get('dispatchedMessageId')==binding['outbox']['id'] and
                event.get('dispatcherCaseId')==case_id and
                event.get('deliveryEvidence')=='BROKER_SEND_ACK_ONLY')

    def _inspect_after_cas(self,db,case_id,binding,old_state):
        try:
            _doc, event=self._read_pair(binding)
        except ProtocolBlocked as exc:
            return {'case_id':case_id,'state':'RECHECK_OR_MANUAL_REVIEW',
                    'reason':str(exc),'servicebus_post_retry_permitted':False}
        if self._confirmed_remote_marker(event,case_id,binding):
            if old_state!='DISPATCHED_VERIFIED':
                self._move(db,case_id,old_state,'DISPATCHED_VERIFIED')
            return {'case_id':case_id,'state':'BROKER_ACK_AND_COSMOS_MARK_REVERIFIED_OFFLINE_ONLY',
                    'servicebus_post_retry_permitted':False,'scan_clean':False,
                    'consumer_processed':False, 'release':'NO_GO'}
        return {'case_id':case_id,'state':'COSMOS_MARK_NOT_CONFIRMED_MANUAL_REVIEW',
                'servicebus_post_retry_permitted':False,'cosmos_put_retry_permitted':False}

    def resume(self,case_id):
        """Attempt a single broker POST, then a single ETag-conditional Cosmos PUT.

        A crash after SEND_INTENT, or after CAS_INTENT, freezes all further writes
        unless explicit outside-of-this-protocol manual remediation takes place.
        """
        with self._locked(), self._db() as db:
            source_case,binding,state,_=self._row(db,case_id)
            # Validate the external source before progressing. A T129 change or
            # blob corruption is never permitted to quietly authorize a send.
            origin=self._binding_from_saga(self.saga.verified_binding(source_case))
            if _canonical(origin)!=_canonical(binding):
                raise ProtocolBlocked('DISPATCH_SOURCE_REBOUND')
            if state in ('CAS_INTENT','DISPATCHED_VERIFIED','REVIEW_REQUIRED'):
                return self._inspect_after_cas(db,case_id,binding,state)
            if state=='SEND_INTENT':
                try:
                    self._read_pair(binding)
                except ProtocolBlocked:
                    pass
                return {'case_id':case_id,'state':'BROKER_SEND_UNKNOWN_NO_AUTO_RETRY',
                        'servicebus_post_retry_permitted':False, 'operator_review':True}
            if state=='REGISTERED':
                doc,event=self._read_pair(binding)
                if doc['status'] != 'PENDING_SCAN':
                    raise ProtocolBlocked('DISPATCH_DOCUMENT_NO_LONGER_PENDING_SCAN')
                if (event['status']!='PENDING_DISPATCH' or
                        any(key in event for key in ('dispatchedMessageId',
                                                       'dispatcherCaseId', 'deliveryEvidence'))):
                    raise ProtocolBlocked('DISPATCH_PREEXISTING_MARKER_REVIEW')
                self._move(db,case_id,'REGISTERED','SEND_INTENT')
                payload=self._event_payload(binding)
                try:
                    response=self.bus.send(binding['outbox']['id'],payload)
                    if not isinstance(response,Response) or response.status!=201:
                        raise ProtocolBlocked('DISPATCH_BROKER_ACK_INVALID')
                except ProtocolBlocked as exc:
                    return {'case_id':case_id,'state':'BROKER_SEND_UNKNOWN_NO_AUTO_RETRY',
                            'reason':str(exc),'servicebus_post_retry_permitted':False}
                self._move(db,case_id,'SEND_INTENT','BROKER_ACK')
                state='BROKER_ACK'
            if state=='BROKER_ACK':
                _doc,event=self._read_pair(binding)
                if event['status']!='PENDING_DISPATCH':
                    return self._inspect_after_cas(db,case_id,binding,state)
                etag=event.get('_etag')
                if not isinstance(etag,str) or not _ETAG.fullmatch(etag):
                    raise ProtocolBlocked('DISPATCH_COSMOS_ETAG_MISSING')
                next_row={k:v for k,v in event.items() if not k.startswith('_')}
                next_row.update({'status':'DISPATCHED',
                                 'dispatchedMessageId':binding['outbox']['id'],
                                 'dispatcherCaseId':case_id,
                                 'deliveryEvidence':'BROKER_SEND_ACK_ONLY'})
                self._move(db,case_id,'BROKER_ACK','CAS_INTENT')
                try:
                    r=self.cosmos.replace_if_match(partition_key=binding['partition_key'],
                                                   document=next_row,etag=etag)
                    if not isinstance(r,Response) or r.status!=200:
                        raise ProtocolBlocked('DISPATCH_CAS_ACK_INVALID')
                except ProtocolBlocked as exc:
                    return {'case_id':case_id,'state':'COSMOS_MARK_UNKNOWN_NO_AUTO_RETRY',
                            'reason':str(exc),'cosmos_put_retry_permitted':False}
                return self._inspect_after_cas(db,case_id,binding,'CAS_INTENT')
            raise ProtocolBlocked('DISPATCH_ILLEGAL_STATE')


def classify_scan_or_dlq_observation(*, event, expected_message_id, source, max_delivery_count=10):
    """Passive operator triage; never asserts scan CLEAN or releases a document.

    `source` is a caller-provided observation label, not attested Azure evidence.
    The function does not open a Service Bus DLQ, settle, or re-drive messages.
    """
    if source not in ('document-jobs','document-jobs-dlq','scan-results'):
        raise ProtocolBlocked('TRIAGE_SOURCE_UNTRUSTED')
    if not isinstance(expected_message_id,str) or not _ID.fullmatch(expected_message_id):
        raise ProtocolBlocked('TRIAGE_MESSAGE_ID_INVALID')
    if not isinstance(event,dict) or event.get('messageId')!=expected_message_id:
        raise ProtocolBlocked('TRIAGE_MESSAGE_ID_MISMATCH')
    if type(max_delivery_count) is not int or not 1<=max_delivery_count<=100:
        raise ProtocolBlocked('TRIAGE_RETRY_BUDGET_INVALID')
    count=event.get('deliveryCount')
    if type(count) is not int or not 0<=count<=100000:
        raise ProtocolBlocked('TRIAGE_DELIVERY_COUNT_INVALID')
    if source=='scan-results':
        if not isinstance(event.get('documentId'),str) or not _ID.fullmatch(event['documentId']):
            raise ProtocolBlocked('TRIAGE_SCAN_DOCUMENT_ID_INVALID')
        kind='UNVERIFIED_SCAN_RESULT_MANUAL_REVIEW'
    elif source=='document-jobs-dlq' or count>=max_delivery_count:
        kind='DLQ_OR_MAX_DELIVERY_MANUAL_REVIEW'
    else:
        kind='DELIVERY_PENDING_OR_REDELIVERY_REVIEW'
    return {'classification':kind,'scan_clean':False,'dlq_redrive_authorized':False,
            'document_release_authorized':False,'broker_settlement_performed':False}
