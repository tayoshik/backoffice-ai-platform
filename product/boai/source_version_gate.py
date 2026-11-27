"""T137: read-only, synthetic original/Blob-version/scan evidence binding.

A matching set of caller-supplied evidence DOES NOT prove Defender provenance,
protected storage of a pin, tag immutability, Azure RBAC, or document safety.
This module never connects to Azure or writes state. PENDING_SCAN is invariant.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import math
import re

from .defender_origin_gate import OriginBinding, evaluate_origin, _etag, _time
from .blob_tag_rights_audit import audit_quarantine_hcl

MAX_BYTES = 2_097_152   # contract/test fixture limit, NOT the production upload limit
MAX_EVENT = 64_000
SHA = re.compile(r"[a-f0-9]{64}\Z")
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,126}\Z")
UUID = re.compile(r"[a-fA-F0-9]{8}-[a-fA-F0-9]{4}-[a-fA-F0-9]{4}-[a-fA-F0-9]{4}-[a-fA-F0-9]{12}\Z")
VERSION = re.compile(r"20[0-9]{2}-[01][0-9]-[0-3][0-9]T[0-2][0-9]:[0-5][0-9]:[0-5][0-9](?:\.[0-9]{1,7})?Z\Z")
RESULT_TAG = 'Malware scanning scan result'
TIME_TAG = 'Malware scanning scan time UTC'


def _hold(state: str, reason: str, *, matches=False, design='NOT_EVALUATED') -> dict:
    return {'state': state, 'reason': reason, 'case_evidence_consistent': matches,
            'design_review': design, 'publisher_attested': False,
            'defender_verified_clean': False, 'document_release_authorized': False,
            'document_state': 'PENDING_SCAN', 'tags_immutable': False,
            'etag_proves_tag_integrity': False, 'azure_environment_verified': False,
            'evidence_scope': 'SYNTHETIC_UNTRUSTED_SNAPSHOTS'}


def _utc(value: str):
    if not isinstance(value, str) or not VERSION.fullmatch(value):
        raise ValueError('timestamp is not strict UTC')
    return _time(value)


def _strict_pairs(pairs):
    d = {}
    for k,v in pairs:
        if k in d:
            raise ValueError('duplicate JSON field')
        d[k] = v
    return d


def _fingerprint(tags):
    return hashlib.sha256(json.dumps(tags, sort_keys=True, separators=(',', ':'),
                                      ensure_ascii=True).encode('utf-8')).hexdigest()


@dataclass(frozen=True)
class CasePin:
    source_case_id: str
    dispatch_case_id: str
    document_id: str
    outbox_id: str
    partition_key: str
    account: str
    container: str
    blob_id: str
    blob_etag: str
    blob_version_id: str
    source_sha256: str
    source_size: int
    document_cosmos_etag: str
    outbox_cosmos_etag: str
    event_id: str
    message_id: str
    correlation_id: str
    scan_finished_utc: str
    tag_fingerprint: str
    topic_id: str
    defender_resource_id: str
    subscription_id: str
    workspace_id: str

    def __post_init__(self):
        try:
            for x in (self.source_case_id, self.dispatch_case_id, self.document_id,
                      self.outbox_id, self.partition_key, self.account, self.container,
                      self.blob_id, self.message_id, self.correlation_id):
                if not isinstance(x,str) or not ID.fullmatch(x):
                    raise ValueError('unsafe identifier')
            if not isinstance(self.event_id,str) or not UUID.fullmatch(self.event_id):
                raise ValueError('invalid event UUID')
            if not isinstance(self.source_sha256,str) or not SHA.fullmatch(self.source_sha256):
                raise ValueError('source SHA-256 invalid')
            if not isinstance(self.tag_fingerprint,str) or not SHA.fullmatch(self.tag_fingerprint):
                raise ValueError('tag evidence fingerprint invalid')
            if type(self.source_size) is not int or not 0 < self.source_size <= MAX_BYTES:
                raise ValueError('invalid source size')
            _etag(self.blob_etag)
            _utc(self.blob_version_id)
            _utc(self.scan_finished_utc)
            if _utc(self.scan_finished_utc) < _utc(self.blob_version_id):
                raise ValueError('scan precedes document version')
            for x in (self.document_cosmos_etag, self.outbox_cosmos_etag):
                if not isinstance(x,str) or not 1<=len(x)<=128 or any(ord(c)<33 for c in x):
                    raise ValueError('invalid cosmos ETag')
            OriginBinding(self.account,self.container,self.blob_id,self.blob_etag,
                          self.source_sha256,self.correlation_id,self.scan_finished_utc,
                          self.topic_id,self.defender_resource_id,self.workspace_id,
                          self.subscription_id)
        except (TypeError, ValueError) as exc:
            raise ValueError('invalid immutable case pin') from exc

    @property
    def blob_uri(self):
        return f'https://{self.account}.blob.core.windows.net/{self.container}/{self.blob_id}'


def _eq_digest(raw, expected):
    return isinstance(raw,bytes) and 0 < len(raw) <= MAX_BYTES and hashlib.sha256(raw).hexdigest() == expected


def _blob_snapshot_valid(value, p):
    if not isinstance(value,dict) or set(value)!= {'uri','etag','version_id','size'}:
        return False
    try:
        return (value['uri']==p.blob_uri and _etag(value['etag'])==_etag(p.blob_etag)
                and value['version_id']==p.blob_version_id and
                type(value['size']) is int and value['size']==p.source_size)
    except (TypeError,ValueError):
        return False


def _tags_valid(tag_read,p):
    if not isinstance(tag_read,dict) or set(tag_read)!={'version_id','tags'} or tag_read['version_id']!=p.blob_version_id:
        return False
    t=tag_read['tags']
    if not isinstance(t,dict) or set(t)!={RESULT_TAG,TIME_TAG} or any(not isinstance(x,str) for x in t.values()):
        return False
    if t[RESULT_TAG]!='No threats found' or t[TIME_TAG]!=p.scan_finished_utc:
        return False
    return _fingerprint(t)==p.tag_fingerprint


def reconcile_case(pin, snapshot, *, now, current_quarantine_hcl):
    """Fully read-only synthetic case/version correlation; no release pathway.

    Unlike T129-T132, this new reference requires explicit Blob VersionId and
    a pinned tag fingerprint. Existing T129/Cosmos schemas still lack those:
    integration/migration remains OPEN. All snapshot sources are user supplied.
    """
    if not isinstance(pin,CasePin):
        return _hold('HOLD_POLICY','missing fixed case')
    if (not isinstance(snapshot,dict) or set(snapshot)!={
            'source_bytes','blob_bytes','head_before','head_after','document','outbox',
            'event_json','inbox','tags_before','tags_after','t132','monitor','log_rows'}):
        return _hold('HOLD_SNAPSHOT','incomplete or additional evidence input')
    if type(now) not in (int,float) or not math.isfinite(now):
        return _hold('HOLD_CLOCK','invalid simulated clock')
    if not _eq_digest(snapshot['source_bytes'],pin.source_sha256) or len(snapshot['source_bytes'])!=pin.source_size:
        return _hold('HOLD_SOURCE','source bytes/size do not match immutable case pin')
    if not _eq_digest(snapshot['blob_bytes'],pin.source_sha256) or snapshot['blob_bytes']!=snapshot['source_bytes']:
        return _hold('HOLD_BLOB_CONTENT','pinned Blob readback differs from source bytes')
    if not _blob_snapshot_valid(snapshot['head_before'],pin) or not _blob_snapshot_valid(snapshot['head_after'],pin):
        return _hold('HOLD_BLOB_VERSION','HEAD before/after does not identify same pinned version')
    doc=snapshot['document'];out=snapshot['outbox']
    if not isinstance(doc,dict) or set(doc)!={
        'id','partitionKey','blobId','blobVersionId','contentSha256','status','_etag'}:
        return _hold('HOLD_DOCUMENT','document schema missing version binding')
    if any(doc[k]!=v for k,v in {
        'id':pin.document_id,'partitionKey':pin.partition_key,'blobId':pin.blob_id,
        'blobVersionId':pin.blob_version_id,'contentSha256':pin.source_sha256,
        'status':'PENDING_SCAN','_etag':pin.document_cosmos_etag}.items()):
        return _hold('HOLD_DOCUMENT','document identity, ETag or status changed')
    if not isinstance(out,dict) or set(out)!={
        'id','documentId','partitionKey','blobId','blobVersionId','contentSha256',
        'status','dispatchedMessageId','_etag'}:
        return _hold('HOLD_OUTBOX','outbox schema missing version binding')
    if any(out[k]!=v for k,v in {
        'id':pin.outbox_id,'documentId':pin.document_id,
        'partitionKey':pin.partition_key,'blobId':pin.blob_id,
        'blobVersionId':pin.blob_version_id,'contentSha256':pin.source_sha256,
        'status':'DISPATCHED','dispatchedMessageId':pin.outbox_id,
        '_etag':pin.outbox_cosmos_etag}.items()):
        return _hold('HOLD_OUTBOX','outbox identity, CAS ETag or dispatch changed')
    raw=snapshot['event_json']
    if not isinstance(raw,bytes) or not 1<=len(raw)<=MAX_EVENT:
        return _hold('HOLD_EVENT','missing or unbounded event')
    try:
        event=json.loads(raw.decode('utf-8'),object_pairs_hook=_strict_pairs)
    except (ValueError,UnicodeError,RecursionError):
        return _hold('HOLD_EVENT','malformed or duplicated event JSON')
    if not isinstance(event,dict) or set(event)!={
            'id','eventType','dataVersion','metadataVersion','topic','subject',
            'eventTime','data'} or not isinstance(event['data'],dict):
        return _hold('HOLD_EVENT','event schema invalid')
    d=event['data']
    if set(d)!={'blobUri','eTag','correlationId','scanFinishedTimeUtc',
               'scanResultType','scanResultDetails'}:
        return _hold('HOLD_EVENT','event fields incomplete')
    detail=d['scanResultDetails']
    try:
        if (not isinstance(detail,dict) or detail!={'sha256':pin.source_sha256,'malwareNamesFound':[]}
            or event['id'].lower()!=pin.event_id.lower() or
            event['eventType']!='Microsoft.Security.MalwareScanningResult' or
            event['dataVersion']!='1.0' or event['metadataVersion']!='1' or
            event['topic']!=pin.topic_id or
            event['subject']!=f'storageAccounts/{pin.account}/containers/{pin.container}/blobs/{pin.blob_id}' or
            d['blobUri']!=pin.blob_uri or _etag(d['eTag'])!=_etag(pin.blob_etag) or
            d['correlationId']!=pin.correlation_id or
            d['scanFinishedTimeUtc']!=pin.scan_finished_utc or
            d['scanResultType']!='No threats found'):
            return _hold('HOLD_EVENT','scan-result candidate not bound to pinned original')
        event_time=_utc(event['eventTime']);scan_time=_utc(pin.scan_finished_utc)
        if not 0<=event_time-scan_time<=300 or not now-86400<=scan_time<=now+120 or event_time>now+120:
            return _hold('HOLD_EVENT_TIME','stale, late, or future scan candidate')
    except (TypeError,ValueError,AttributeError):
        return _hold('HOLD_EVENT','invalid event fields')
    inbox=snapshot['inbox']
    if not isinstance(inbox,dict) or set(inbox)!={
            'case_id','event_id','message_id','event_sha256',
            'classification','state','content_sha256','blob_version_id'}:
        return _hold('HOLD_INBOX','missing immutable T131 journal reference')
    if any(inbox[k]!=v for k,v in {
        'case_id':pin.dispatch_case_id,'event_id':pin.event_id,
        'message_id':pin.message_id,
        'event_sha256':hashlib.sha256(raw).hexdigest(),
        'classification':'NO_THREATS_CANDIDATE','state':'SETTLED_EVIDENCE_UNATTESTED',
        'content_sha256':pin.source_sha256,'blob_version_id':pin.blob_version_id}.items()):
        return _hold('HOLD_INBOX','journal digest, event/message, or version changed')
    if not _tags_valid(snapshot['tags_before'],pin) or not _tags_valid(snapshot['tags_after'],pin):
        return _hold('HOLD_TAGS','tag fingerprint, time, or version changed despite possibly stable ETag')
    t132=snapshot['t132']
    if (not isinstance(t132,dict) or set(t132)!={
            'state','document_state','publisher_attested','document_release_authorized'}
        or t132!={'state':'MATCHED_UNATTESTED','document_state':'PENDING_SCAN',
                  'publisher_attested':False,'document_release_authorized':False}):
        return _hold('HOLD_T132','tag gate failed or falsely attests clearance')
    origin=OriginBinding(pin.account,pin.container,pin.blob_id,pin.blob_etag,
                         pin.source_sha256,pin.correlation_id,pin.scan_finished_utc,
                         pin.topic_id,pin.defender_resource_id,pin.workspace_id,
                         pin.subscription_id)
    corroboration=evaluate_origin(origin,t132,snapshot['log_rows'],now=now)
    if corroboration['state']!='CORROBORATED_UNATTESTED':
        return _hold('HOLD_LOG','independent synthetic log did not corroborate the case')
    monitor=snapshot['monitor']
    if (not isinstance(monitor,dict) or set(monitor)!={
            'state','publisher_attested','defender_verified_clean',
            'document_release_authorized','document_state'}
        or monitor!={'state':'CORROBORATED_UNATTESTED','publisher_attested':False,
                     'defender_verified_clean':False,'document_release_authorized':False,
                     'document_state':'PENDING_SCAN'}):
        return _hold('HOLD_MONITOR','Monitor transport reference was not corroborated')
    design=audit_quarantine_hcl(current_quarantine_hcl)
    if design['state']!='HOLD_DESIGN_CONTENT_WRITER':
        return _hold('HOLD_DESIGN_UNVERIFIED','unrecognized/missing HCL design',matches=True,
                     design=design['state'])
    # The case evidence matches, but real Terraform STILL has a Blob content
    # writer at quarantine. This is an explicitly unresolved security hold.
    return _hold('EVIDENCE_BOUND_UNATTESTED_DESIGN_HOLD',
                 'synthetic evidence matches; writer and tag provenance unverified',
                 matches=True,design='HOLD_DESIGN_CONTENT_WRITER')
