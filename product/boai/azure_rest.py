"""T116 offline-auditable Azure REST protocol adapters (Python stdlib only).

Not wired to the development product or authorized to deploy. No implicit fallback
from missing credentials, scans, policy or transactional outbox to insecure behavior.
"""
from __future__ import annotations

from dataclasses import dataclass
from email.utils import formatdate
import json
import os
import re
import ssl
import threading
import time
from urllib.parse import quote, urlencode, urlsplit
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener, HTTPSHandler

_RESOURCE = {
    'blob': 'https://storage.azure.com/',
    'cosmos': 'https://cosmos.azure.com/',
    'servicebus': 'https://servicebus.azure.net/',
    'search': 'https://search.azure.com/',
}
_HOST_SUFFIX = {'blob': '.blob.core.windows.net',
                'cosmos': '.documents.azure.com',
                'servicebus': '.servicebus.windows.net',
                'search': '.search.windows.net'}
_ALLOWED = re.compile(r'^[a-z][a-z0-9-]{2,62}$')
_ID = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$')
_ETAG = re.compile(r'^\"[^\"\r\n]{1,180}\"$')
_SHA = re.compile(r'^[0-9a-f]{64}$')


class ProtocolBlocked(RuntimeError):
    """Sanitized fail-closed error (never includes URLs, tokens or response body)."""


@dataclass(frozen=True)
class Response:
    status: int
    headers: dict
    body: bytes = b''


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ProtocolBlocked('REDIRECT_NOT_ALLOWED')


def _json_bytes(value, *, maximum=128_000):
    data = json.dumps(value, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode()
    if len(data) > maximum:
        raise ProtocolBlocked('PAYLOAD_TOO_LARGE')
    return data


def _strict_json(data: bytes, maximum=1_000_000):
    if not isinstance(data, bytes) or len(data) > maximum:
        raise ProtocolBlocked('RESPONSE_SIZE_INVALID')
    def unique(pairs):
        out = {}
        for k, v in pairs:
            if k in out:
                raise ValueError('duplicate JSON key')
            out[k] = v
        return out
    try:
        return json.loads(data.decode('utf-8'), object_pairs_hook=unique,
                          parse_constant=lambda x: (_ for _ in ()).throw(ValueError('nonfinite')))
    except (ValueError, UnicodeError) as exc:
        raise ProtocolBlocked('MALFORMED_RESPONSE_JSON') from None


def _header(headers, name):
    return next((v for k,v in headers.items() if k.lower() == name.lower()), None)


def _response_valid(r, *, allow_missing=False):
    if not isinstance(r, Response) or type(r.status) is not int or not isinstance(r.headers, dict) or not isinstance(r.body, bytes):
        raise ProtocolBlocked('INVALID_TRANSPORT_RESPONSE')
    if len(r.body) > 1_000_000:
        raise ProtocolBlocked('RESPONSE_SIZE_INVALID')
    if not 200 <= r.status < 300 and not (allow_missing and r.status == 404):
        raise ProtocolBlocked('REMOTE_HTTP_REJECTED')
    return r


class UrlLibTransport:
    """Production transport; injected fake transport used in all T116 tests."""
    def __init__(self):
        self.opener = build_opener(ProxyHandler({}), HTTPSHandler(context=ssl.create_default_context()), _NoRedirect())

    def __call__(self, method: str, url: str, headers: dict, body: bytes | None):
        req = Request(url, data=body if body is not None else None, headers=headers, method=method)
        try:
            with self.opener.open(req, timeout=10) as f:
                # Never download unbounded service responses.
                data = f.read(1_000_001)
                return Response(f.status, dict(f.headers.items()), data)
        except HTTPError as e:
            return Response(e.code, {}, b'')
        except (URLError, TimeoutError, OSError):
            raise ProtocolBlocked('NETWORK_UNAVAILABLE') from None


class ManagedIdentity:
    """App Service / Container Apps runtime endpoint only; no CLI or IMDS fallback."""
    def __init__(self, *, endpoint=None, header=None, client_id=None, fetch=None, now=None):
        self.endpoint = endpoint if endpoint is not None else os.environ.get('IDENTITY_ENDPOINT', '')
        self.header = header if header is not None else os.environ.get('IDENTITY_HEADER', '')
        self.client_id = client_id if client_id is not None else os.environ.get('AZURE_CLIENT_ID', '')
        self.fetch = fetch or self._fetch
        self.now = now or time.time
        self.cache = {}
        self.lock = threading.Lock()

    @staticmethod
    def _validate_endpoint(endpoint: str):
        p = urlsplit(endpoint)
        # The local managed-identity broker runs on loopback or trusted link-local IP.
        if p.scheme != 'http' or p.query or p.hostname not in {'127.0.0.1', 'localhost', '169.254.129.2', '169.254.169.254'} or p.username or p.password or p.fragment:
            raise ProtocolBlocked('IDENTITY_ENDPOINT_NOT_LOCAL')
        if p.path not in ('/msi/token', '/metadata/identity/oauth2/token') and not p.path.endswith('/msi/token'):
            raise ProtocolBlocked('IDENTITY_ENDPOINT_PATH_UNEXPECTED')

    @staticmethod
    def _fetch(url, headers):
        opener = build_opener(ProxyHandler({}), _NoRedirect())
        try:
            with opener.open(Request(url, headers=headers, method='GET'), timeout=4) as f:
                return f.read(32769)
        except (HTTPError, URLError, OSError, TimeoutError):
            raise ProtocolBlocked('MANAGED_IDENTITY_UNAVAILABLE') from None

    def token(self, service: str):
        if service not in _RESOURCE:
            raise ProtocolBlocked('UNSUPPORTED_TOKEN_AUDIENCE')
        now = self.now()
        with self.lock:
            cached = self.cache.get(service)
            if cached and cached[1] - now > 120:
                return cached[0]
            if not isinstance(self.header, str) or not self.header or not self.endpoint:
                raise ProtocolBlocked('MANAGED_IDENTITY_NOT_CONFIGURED')
            self._validate_endpoint(self.endpoint)
            if self.client_id and not re.fullmatch(r'[0-9a-fA-F-]{36}', self.client_id):
                raise ProtocolBlocked('MANAGED_IDENTITY_CLIENT_ID_INVALID')
            # A resource-specific token is necessary; never reuse across Azure services.
            q = {'api-version': '2019-08-01', 'resource': _RESOURCE[service]}
            if self.client_id:
                q['client_id'] = self.client_id
            sep = '&' if '?' in self.endpoint else '?'
            data = self.fetch(self.endpoint + sep + urlencode(q), {'X-IDENTITY-HEADER': self.header})
            r = _strict_json(data, maximum=32768)
            try:
                token, exp = r['access_token'], int(r['expires_on'])
            except (KeyError, ValueError, TypeError):
                raise ProtocolBlocked('INVALID_MANAGED_IDENTITY_RESULT') from None
            if not isinstance(token, str) or not token or any(ch in token for ch in '\r\n') or exp <= now + 120:
                raise ProtocolBlocked('INVALID_MANAGED_IDENTITY_RESULT')
            self.cache[service] = (token, exp)
            return token


class AzureRest:
    def __init__(self, identity: ManagedIdentity, transport=None):
        self.identity = identity
        self.transport = transport or UrlLibTransport()

    def call(self, service, host, method, path, *, headers=None, body=None, allow_missing=False):
        suffix = _HOST_SUFFIX.get(service)
        if not suffix or not isinstance(host, str) or not host.endswith(suffix):
            raise ProtocolBlocked('UNAPPROVED_AZURE_HOST')
        prefix = host[:-len(suffix)]
        if not _ALLOWED.fullmatch(prefix):
            raise ProtocolBlocked('UNAPPROVED_AZURE_HOST')
        if (not isinstance(path, str) or not path.startswith('/') or '//' in path or
            any(x in path for x in ('\\', '#', '\r', '\n', '..', '@'))):
            raise ProtocolBlocked('UNSAFE_REST_PATH')
        if method not in ('GET', 'POST', 'PUT', 'DELETE'):
            raise ProtocolBlocked('UNSUPPORTED_METHOD')
        if type(allow_missing) is not bool or (allow_missing and method != 'GET'):
            raise ProtocolBlocked('MISSING_STATUS_OVERRIDE_DENIED')
        if body is not None and (not isinstance(body, bytes) or len(body) > 128_000):
            raise ProtocolBlocked('PAYLOAD_TOO_LARGE')
        h = dict(headers or {})
        if any(k.lower() in {'authorization','host','cookie','proxy-authorization'} for k in h):
            raise ProtocolBlocked('AUTH_HEADER_OVERRIDE_DENIED')
        tok = self.identity.token(service)
        h['Authorization'] = quote('type=aad&ver=1.0&sig='+tok,safe='') if service == 'cosmos' else 'Bearer '+tok
        return _response_valid(self.transport(method, f'https://{host}{path}', h, body), allow_missing=allow_missing)


def _name(s):
    if not isinstance(s,str) or not _ID.fullmatch(s):
        raise ProtocolBlocked('INVALID_RESOURCE_IDENTIFIER')
    return s


class BlobRest:
    def __init__(self, rest: AzureRest, account: str, quarantine_container: str):
        self.rest, self.host = rest, f'{_name(account)}.blob.core.windows.net'
        self.container = _name(quarantine_container)

    def put_quarantine(self, blob_id: str, data: bytes):
        _name(blob_id)
        if not isinstance(data,bytes) or not 0 < len(data) <= 65536:
            raise ProtocolBlocked('INVALID_BLOB_SIZE')
        return self.rest.call('blob', self.host, 'PUT', f'/{self.container}/{blob_id}', body=data,
           headers={'x-ms-version':'2023-11-03', 'x-ms-date':formatdate(usegmt=True),
                    'x-ms-blob-type':'BlockBlob','Content-Type':'application/octet-stream',
                    'If-None-Match':'*'})


class CosmosRest:
    """Single-document metadata writes ONLY. NOT an atomic document+outbox batch."""
    def __init__(self, rest: AzureRest, account, database, container):
        self.rest,self.host = rest,f'{_name(account)}.documents.azure.com'
        self.path=f'/dbs/{_name(database)}/colls/{_name(container)}/docs'

    def _headers(self, partition_key: str):
        _name(partition_key)
        return {'x-ms-version':'2018-12-31', 'x-ms-date':formatdate(usegmt=True),
                'x-ms-documentdb-partitionkey':json.dumps([partition_key],separators=(',',':'))}

    def create_metadata(self, *, partition_key: str, document: dict):
        if not isinstance(document,dict) or document.get('partitionKey') != partition_key or not isinstance(document.get('id'),str):
            raise ProtocolBlocked('PARTITION_KEY_MISMATCH')
        _name(document['id'])
        data = _json_bytes(document)
        h = self._headers(partition_key)
        h.update({'Content-Type':'application/json','If-None-Match':'*'})
        return self.rest.call('cosmos',self.host,'POST',self.path,body=data,headers=h)

    def get_metadata(self, *, partition_key: str, doc_id: str):
        return self.rest.call('cosmos',self.host,'GET',self.path+'/'+_name(doc_id),headers=self._headers(partition_key))

    def get_optional_metadata(self, *, partition_key: str, doc_id: str):
        """Read a fixed-ID item; 404 means NOT VISIBLE on this single read.

        Unlike get_metadata, missing is an explicit observation only; callers
        must never infer rollback or permission to recreate/delete from 404.
        """
        h = self._headers(partition_key)
        r = self.rest.call('cosmos', self.host, 'GET', self.path+'/'+_name(doc_id),
                           headers=h, allow_missing=True)
        if r.status == 404:
            return None
        obj = _strict_json(r.body)
        if not isinstance(obj, dict) or obj.get('id') != doc_id or obj.get('partitionKey') != partition_key:
            raise ProtocolBlocked('COSMOS_OPTIONAL_READ_MISMATCH')
        return obj

    def replace_if_match(self, *, partition_key: str, document: dict, etag: str):
        if not _ETAG.fullmatch(etag) or not isinstance(document,dict) or document.get('partitionKey') != partition_key or not isinstance(document.get('id'),str):
            raise ProtocolBlocked('COSMOS_CAS_PRECONDITION_MISSING')
        h=self._headers(partition_key)
        h.update({'Content-Type':'application/json','If-Match':etag})
        return self.rest.call('cosmos',self.host,'PUT',self.path+'/'+_name(document['id']),
                              headers=h,body=_json_bytes(document))

    @staticmethod
    def _document_outbox_inputs(partition_key, document, outbox):
        """Validate the shared partition, stable IDs and source binding before I/O."""
        if not isinstance(partition_key, str) or not _ID.fullmatch(partition_key):
            raise ProtocolBlocked('COSMOS_BATCH_INPUT_INVALID')
        if not isinstance(document, dict) or not isinstance(outbox, dict):
            raise ProtocolBlocked('COSMOS_BATCH_INPUT_INVALID')
        for record in (document, outbox):
            if not isinstance(record.get('id'), str) or not _ID.fullmatch(record['id']):
                raise ProtocolBlocked('COSMOS_BATCH_INPUT_INVALID')
            if record.get('partitionKey') != partition_key:
                raise ProtocolBlocked('PARTITION_KEY_MISMATCH')
            if not isinstance(record.get('contentSha256'), str) or not _SHA.fullmatch(record['contentSha256']):
                raise ProtocolBlocked('COSMOS_CONTENT_BINDING_INVALID')
        if document['id'] == outbox['id'] or outbox.get('documentId') != document['id']:
            raise ProtocolBlocked('COSMOS_OUTBOX_REFERENCE_INVALID')
        if document['contentSha256'] != outbox['contentSha256']:
            raise ProtocolBlocked('COSMOS_CONTENT_BINDING_INVALID')
        if document.get('recordType') != 'Document' or outbox.get('recordType') != 'Outbox':
            raise ProtocolBlocked('COSMOS_BATCH_RECORD_TYPE_INVALID')
        if (document.get('status') != 'PENDING_SCAN' or
                outbox.get('status') != 'PENDING_DISPATCH' or
                outbox.get('eventType') != 'SCAN_REQUESTED'):
            raise ProtocolBlocked('COSMOS_BATCH_UNSAFE_INITIAL_STATE')

    @staticmethod
    def _assert_batch_committed(response_body):
        # Batch HTTP 200 or 207 is not enough: success is per operation.
        obj = _strict_json(response_body, maximum=1000000)
        if (not isinstance(obj, list) or len(obj) != 2 or
                not all(isinstance(item, dict) and type(item.get('statusCode')) is int
                        and item['statusCode'] == 201 for item in obj)):
            raise ProtocolBlocked('COSMOS_BATCH_NOT_CONFIRMED')

    def atomic_document_outbox(self, *, partition_key=None, document=None, outbox=None):
        """One Cosmos NoSQL REST transactional batch; never two separate writes.

        Both entries use Create, not Upsert: replay conflicts are surfaced instead
        of overwriting a document or creating another dispatch event. On an
        ambiguous network outcome, explicitly reconcile via confirm_document_outbox.
        This adapter is not wired to the local product or live Azure environment.
        """
        self._document_outbox_inputs(partition_key, document, outbox)
        data = _json_bytes([
            {'operationType': 'Create', 'resourceBody': document},
            {'operationType': 'Create', 'resourceBody': outbox},
        ], maximum=128000)
        headers = self._headers(partition_key)
        headers.update({'Content-Type': 'application/json', 'Accept': 'application/json',
                        'x-ms-cosmos-is-batch-request': 'True',
                        'x-ms-cosmos-batch-atomic': 'True'})
        response = self.rest.call('cosmos', self.host, 'POST', self.path,
                                  headers=headers, body=data)
        self._assert_batch_committed(response.body)
        return {'state': 'COMMITTED_CONFIRMED_OFFLINE_PROTOCOL',
                'document_id': document['id'], 'outbox_id': outbox['id'],
                'content_sha256': document['contentSha256']}

    def confirm_document_outbox(self, *, partition_key=None, document=None, outbox=None):
        """Read-only reconciliation after unknown write outcome; never reissues POST.

        This is NOT an authorization decision or proof of a malware scan.
        The fixed stable IDs and content hash bind the pair; a missing or partial
        pair, changed partition, wrong event type, or unexpected state fails closed.
        """
        self._document_outbox_inputs(partition_key, document, outbox)
        found = []
        for record in (document, outbox):
            response = self.get_metadata(partition_key=partition_key, doc_id=record['id'])
            obj = _strict_json(response.body)
            if (not isinstance(obj, dict) or obj.get('id') != record['id'] or
                    obj.get('partitionKey') != partition_key or
                    obj.get('recordType') != record['recordType'] or
                    obj.get('contentSha256') != record['contentSha256']):
                raise ProtocolBlocked('COSMOS_RECONCILIATION_MISMATCH')
            found.append(obj)
        if found[1].get('documentId') != document['id'] or found[1].get('eventType') != 'SCAN_REQUESTED':
            raise ProtocolBlocked('COSMOS_RECONCILIATION_MISMATCH')
        if found[0].get('status') not in ('PENDING_SCAN', 'SCAN_APPROVED', 'SCAN_REJECTED'):
            raise ProtocolBlocked('COSMOS_RECONCILIATION_STATE_INVALID')
        if found[1].get('status') not in ('PENDING_DISPATCH', 'DISPATCHED'):
            raise ProtocolBlocked('COSMOS_RECONCILIATION_STATE_INVALID')
        return {'state': 'BOTH_RECORDS_PRESENT_OFFLINE_PROTOCOL',
                'document_id': document['id'], 'outbox_id': outbox['id'],
                'content_sha256': document['contentSha256']}


class ServiceBusRest:
    def __init__(self,rest: AzureRest, namespace, queue):
        self.rest,self.host,self.path=rest,f'{_name(namespace)}.servicebus.windows.net','/'+_name(queue)+'/messages'

    def send(self, message_id: str, payload: dict):
        _name(message_id)
        h={'Content-Type':'application/json','BrokerProperties':json.dumps({'MessageId':message_id},separators=(',',':'))}
        return self.rest.call('servicebus',self.host,'POST',self.path,headers=h,body=_json_bytes(payload))

    def peek_lock(self):
        r=self.rest.call('servicebus',self.host,'POST',self.path+'/head',headers={'Content-Length':'0'},body=b'')
        raw=_header(r.headers,'BrokerProperties')
        if not isinstance(raw,str) or len(raw)>4096:
            raise ProtocolBlocked('BROKER_PROPERTIES_MISSING')
        bp=_strict_json(raw.encode(), maximum=4096)
        if not isinstance(bp,dict) or not all(isinstance(bp.get(x),str) for x in ('MessageId','LockToken')):
            raise ProtocolBlocked('BROKER_LOCK_METADATA_INVALID')
        _name(bp['MessageId'])
        _name(bp['LockToken'])
        # DO NOT return an arbitrary Location URL to the HTTP layer (SSRF).
        path=self.path+'/'+quote(bp['MessageId'],safe='')+'/'+quote(bp['LockToken'],safe='')
        return {'message_id':bp['MessageId'],'lock_token':bp['LockToken'],'settlement_path':path,
                'payload':_strict_json(r.body,maximum=128000)}

    def complete(self, locked: dict):
        if not isinstance(locked,dict) or not all(isinstance(locked.get(k),str) for k in ('message_id','lock_token')):
            raise ProtocolBlocked('SETTLEMENT_LOCK_REQUIRED')
        path=self.path+'/'+_name(locked['message_id'])+'/'+_name(locked['lock_token'])
        return self.rest.call('servicebus',self.host,'DELETE',path)


class SearchRest:
    """Candidate IDs only. Caller MUST independently filter via canonical ACL."""
    def __init__(self,rest: AzureRest,service,index):
        self.rest,self.host,self.index=rest,f'{_name(service)}.search.windows.net',_name(index)

    def query_candidate_ids(self, query: str, department: str):
        _name(department)
        if not isinstance(query,str) or len(query)>200:
            raise ProtocolBlocked('INVALID_SEARCH_QUERY')
        # Restrict to department at index, but NEVER trust index as authorization.
        d={'search':query, 'filter':"departmentId eq '"+department+"'",'select':'id','top':50,'count':False}
        r=self.rest.call('search',self.host,'POST',f'/indexes/{self.index}/docs/search?api-version=2024-07-01',
                         headers={'Content-Type':'application/json'},body=_json_bytes(d))
        obj=_strict_json(r.body)
        if not isinstance(obj,dict) or not isinstance(obj.get('value'),list) or len(obj['value'])>50:
            raise ProtocolBlocked('SEARCH_RESPONSE_INVALID')
        out=[]
        for item in obj['value']:
            if not isinstance(item,dict) or not isinstance(item.get('id'),str):
                raise ProtocolBlocked('SEARCH_CANDIDATE_ID_INVALID')
            out.append(_name(item['id']))
        return out


APPROVED_LOCAL_POLICY = {
    'owner_read': True,
    'same_department_manager_read': True,
    'other_same_department_read_requires_manager_grant': True,
    'cross_department_grants': False,
    'viewer_upload': False,
    'status': 'USER_CONFIRMED_T116_NOT_FORMAL_ENTERPRISE_ST_SIGNOFF',
}


def azure_readiness():
    return {
        'source': 'T131_DEFENDER_SCAN_RESULT_CANDIDATE_OFFLINE_NOT_CONNECTED', 'azure_live_calls': 'NOT_EXECUTED',
        'real_entra_end_user_auth': 'NOT_IMPLEMENTED',
        'cosmos_atomic_document_outbox': 'OFFLINE_PROTOCOL_ONLY_NOT_CONNECTED',
        'blob_block_resume_readback': 'OFFLINE_PROTOCOL_ONLY_NOT_CONNECTED',
        'blob_cosmos_recovery_saga': 'OFFLINE_PROTOCOL_ONLY_NOT_CONNECTED',
        'servicebus_outbox_dispatch': 'OFFLINE_PROTOCOL_ONLY_NOT_CONNECTED',
        'defender_scan_evidence_inbox': 'OFFLINE_CANDIDATE_ONLY_NOT_CONNECTED',
        'defender_scan_tag_corroboration': 'OFFLINE_READ_ONLY_UNATTESTED_NOT_CONNECTED',
        'defender_verified_clean': 'NOT_IMPLEMENTED',
        'search_acl': 'MUST_RECHECK_CANONICAL_COSMOS_POLICY',
        'signed_st': '0/20', 'release': 'NO_GO',
    }
