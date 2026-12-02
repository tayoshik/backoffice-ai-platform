"""T128: fail-closed, restartable Azure Blob block upload (stdlib REST protocol).

Offline-tested only. NOT connected to the T118 product. A local manifest and
content-derived block IDs permit a fresh process to resume after lost replies.
Azure Put Block/Put Block List mechanics are NOT a multi-service transaction.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path
import re
import stat
from email.utils import formatdate
from urllib.parse import quote
from xml.etree import ElementTree as ET

from .azure_rest import AzureRest, ProtocolBlocked, Response, _name, _header, _strict_json

API_VERSION = '2023-11-03'
BLOCK_BYTES = 256 * 1024
MAX_FILE_BYTES = 64 * 1024 * 1024
MAX_BLOCKS = 256
MAX_XML_BYTES = 512 * 1024
_HEX64 = re.compile(r'^[0-9a-f]{64}$')
_B64 = re.compile(r'^[A-Za-z0-9+/]+={0,2}$')
_ACCOUNT = re.compile(r'^[a-z0-9]{3,24}$')
_CONTAINER = re.compile(r'^(?=.{3,63}$)[a-z0-9]+(?:-[a-z0-9]+)*$')


def _blocked(code: str):
    raise ProtocolBlocked(code)


def _file(path):
    """Open a non-symlink regular source file with no-follow semantics."""
    if not isinstance(path, (str, os.PathLike)):
        _blocked('BLOB_SOURCE_PATH_INVALID')
    if not hasattr(os, 'O_NOFOLLOW'):
        _blocked('BLOB_SECURE_FILE_OPEN_UNAVAILABLE')
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | getattr(os, 'O_CLOEXEC', 0))
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode) or st.st_size <= 0 or st.st_size > MAX_FILE_BYTES:
                _blocked('BLOB_SOURCE_SIZE_INVALID')
            return os.fdopen(fd, 'rb')
        except BaseException:
            os.close(fd)
            raise
    except (OSError, ValueError):
        _blocked('BLOB_SOURCE_OPEN_DENIED')


def _hash_file(source):
    digest, md5 = hashlib.sha256(), hashlib.md5(usedforsecurity=False)
    length = 0
    source.seek(0)
    while True:
        chunk = source.read(BLOCK_BYTES)
        if not chunk:
            break
        length += len(chunk)
        if length > MAX_FILE_BYTES:
            _blocked('BLOB_SOURCE_SIZE_INVALID')
        digest.update(chunk)
        md5.update(chunk)
    return length, digest.hexdigest(), base64.b64encode(md5.digest()).decode('ascii')


def _block_id(upload_id, index):
    # 24-byte deterministic binary identifier => 32 base64 chars, equal lengths.
    raw = b'boai128\x00' + bytes.fromhex(upload_id)[:12] + index.to_bytes(4, 'big')
    return base64.b64encode(raw).decode('ascii')


def create_plan(path, blob_id: str, *, block_bytes=BLOCK_BYTES):
    """Bind a fixed blob ID and every block hash to an immutable source snapshot."""
    _name(blob_id)
    if type(block_bytes) is not int or not 64 * 1024 <= block_bytes <= BLOCK_BYTES or block_bytes % (64 * 1024):
        _blocked('BLOB_BLOCK_SIZE_INVALID')
    with _file(path) as f:
        size, source_hash, full_md5 = _hash_file(f)
        count = (size + block_bytes - 1) // block_bytes
        if count > MAX_BLOCKS:
            _blocked('BLOB_BLOCK_COUNT_LIMIT')
        upload_id = hashlib.sha256(f'{blob_id}\x00{size}\x00{source_hash}'.encode()).hexdigest()
        f.seek(0)
        blocks = []
        for index in range(count):
            chunk = f.read(block_bytes)
            if not chunk:
                _blocked('BLOB_SOURCE_CHANGED')
            blocks.append({'index': index, 'id': _block_id(upload_id, index),
                           'size': len(chunk), 'sha256': hashlib.sha256(chunk).hexdigest(),
                           'md5': base64.b64encode(hashlib.md5(chunk, usedforsecurity=False).digest()).decode('ascii')})
        if f.read(1):
            _blocked('BLOB_SOURCE_CHANGED')
        after_size, after_sha, _ = _hash_file(f)
        if after_size != size or after_sha != source_hash:
            _blocked('BLOB_SOURCE_CHANGED')
    return {'schema': 1, 'blob_id': blob_id, 'size': size, 'source_sha256': source_hash,
            'content_md5': full_md5, 'upload_id': upload_id, 'block_bytes': block_bytes,
            'blocks': blocks}


def _validate_plan(plan):
    if not isinstance(plan, dict) or set(plan) != {'schema', 'blob_id', 'size', 'source_sha256',
            'content_md5', 'upload_id', 'block_bytes', 'blocks'} or type(plan['schema']) is not int or plan['schema'] != 1:
        _blocked('BLOB_MANIFEST_INVALID')
    _name(plan['blob_id'])
    if (type(plan['size']) is not int or plan['size'] <= 0 or plan['size'] > MAX_FILE_BYTES or
            type(plan['block_bytes']) is not int or plan['block_bytes'] not in (65536, 131072, 196608, 262144) or
            not isinstance(plan['source_sha256'], str) or not _HEX64.fullmatch(plan['source_sha256']) or
            not isinstance(plan['upload_id'], str) or not _HEX64.fullmatch(plan['upload_id']) or
            not isinstance(plan['content_md5'], str) or not _B64.fullmatch(plan['content_md5']) or
            not isinstance(plan['blocks'], list) or not 1 <= len(plan['blocks']) <= MAX_BLOCKS):
        _blocked('BLOB_MANIFEST_INVALID')
    if (len(plan['blocks']) != (plan['size'] + plan['block_bytes'] - 1)//plan['block_bytes'] or
            plan['upload_id'] != hashlib.sha256(f"{plan['blob_id']}\x00{plan['size']}\x00{plan['source_sha256']}".encode()).hexdigest()):
        _blocked('BLOB_MANIFEST_INVALID')
    for i, block in enumerate(plan['blocks']):
        expected = min(plan['block_bytes'], plan['size'] - i * plan['block_bytes'])
        if (not isinstance(block, dict) or set(block) != {'index','id','size','sha256','md5'} or
                type(block['index']) is not int or block['index'] != i or
                type(block['size']) is not int or block['size'] != expected or
                block['id'] != _block_id(plan['upload_id'],i) or
                not isinstance(block['sha256'], str) or not _HEX64.fullmatch(block['sha256']) or
                not isinstance(block['md5'], str) or not _B64.fullmatch(block['md5'])):
            _blocked('BLOB_MANIFEST_INVALID')
    return plan


def save_plan(plan, manifest_path):
    """Create an evidence manifest without overwriting another in-flight session."""
    _validate_plan(plan)
    data = json.dumps(plan, indent=2, sort_keys=True, ensure_ascii=True).encode('ascii') + b'\n'
    if len(data) > MAX_XML_BYTES:
        _blocked('BLOB_MANIFEST_TOO_LARGE')
    try:
        fd = os.open(manifest_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os,'O_CLOEXEC',0), 0o600)
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
    except FileExistsError:
        _blocked('BLOB_MANIFEST_ALREADY_EXISTS')
    except OSError:
        _blocked('BLOB_MANIFEST_WRITE_DENIED')


def load_plan(manifest_path):
    if not hasattr(os, 'O_NOFOLLOW'):
        _blocked('BLOB_SECURE_FILE_OPEN_UNAVAILABLE')
    try:
        fd = os.open(manifest_path, os.O_RDONLY | os.O_NOFOLLOW | getattr(os, 'O_CLOEXEC', 0))
        with os.fdopen(fd, 'rb') as f:
            if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                _blocked('BLOB_MANIFEST_INVALID')
            data = f.read(MAX_XML_BYTES+1)
    except OSError:
        _blocked('BLOB_MANIFEST_READ_DENIED')
    return _validate_plan(_strict_json(data, maximum=MAX_XML_BYTES))


class BlobBlockUpload:
    """Azure BlockBlob stage, crash resume and *readback SHA-256* verification.

    This protocol is not yet wired to the local Web/API/Worker. It never creates
    Cosmos records, skips Defender, or treats HEAD metadata as a content proof.
    """
    def __init__(self, rest: AzureRest, account: str, container: str):
        self.rest = rest
        if not isinstance(account,str) or not _ACCOUNT.fullmatch(account):
            _blocked('INVALID_RESOURCE_IDENTIFIER')
        if not isinstance(container,str) or not _CONTAINER.fullmatch(container):
            _blocked('BLOB_CONTAINER_NAME_INVALID')
        self.host = f'{account}.blob.core.windows.net'
        self.container = container

    def _call(self, method, blob_id, *, query='', headers=None, body=None):
        _name(blob_id)
        if method not in ('GET', 'PUT', 'HEAD'):
            _blocked('BLOB_UNSUPPORTED_METHOD')
        if query not in ('', '?comp=blocklist&blocklisttype=all', '?comp=blocklist') and not query.startswith('?comp=block&blockid='):
            _blocked('BLOB_QUERY_INVALID')
        if body is not None and (not isinstance(body, bytes) or len(body) > MAX_XML_BYTES):
            _blocked('BLOB_REQUEST_SIZE_LIMIT')
        hdr = {'x-ms-version': API_VERSION, 'x-ms-date': formatdate(usegmt=True)}
        hdr.update(headers or {})
        # Do not accept any arbitrary redirect target, proxy, token or host override.
        if any(k.lower() in ('authorization','host','cookie','proxy-authorization') for k in (headers or {})):
            _blocked('BLOB_AUTH_OVERRIDE_DENIED')
        hdr['Authorization'] = 'Bearer ' + self.rest.identity.token('blob')
        url = f'https://{self.host}/{self.container}/{blob_id}{query}'
        response = self.rest.transport(method, url, hdr, body)
        if not isinstance(response, Response) or type(response.status) is not int or not isinstance(response.headers, dict) or not isinstance(response.body, bytes):
            _blocked('BLOB_RESPONSE_INVALID')
        if len(response.body) > MAX_XML_BYTES:
            _blocked('BLOB_RESPONSE_SIZE_LIMIT')
        return response

    def _head(self, blob_id):
        r = self._call('HEAD', blob_id)
        if r.status == 404:
            return None
        if r.status != 200:
            _blocked('BLOB_HEAD_REJECTED')
        return r

    def _blocklist(self, blob_id):
        r = self._call('GET', blob_id, query='?comp=blocklist&blocklisttype=all')
        if r.status == 404:
            return {}, []
        if r.status != 200:
            _blocked('BLOB_BLOCK_LIST_REJECTED')
        try:
            root = ET.fromstring(r.body)
            if root.tag != 'BlockList':
                raise ValueError('wrong root')
            out, committed = {}, []
            for section in root:
                if section.tag not in ('CommittedBlocks', 'UncommittedBlocks'):
                    raise ValueError('unexpected section')
                for blk in section:
                    if blk.tag != 'Block' or len(blk) != 2:
                        raise ValueError('unexpected block')
                    bid, size = blk.findtext('Name'), blk.findtext('Size')
                    if (not isinstance(bid,str) or not _B64.fullmatch(bid) or
                            not isinstance(size,str) or not size.isdecimal() or int(size) > BLOCK_BYTES):
                        raise ValueError('invalid block')
                    if section.tag == 'CommittedBlocks':
                        committed.append((bid,int(size)))
                    else:
                        if bid in out:
                            raise ValueError('duplicate block')
                        out[bid] = int(size)
            return out, committed
        except (ET.ParseError, ValueError, TypeError):
            _blocked('BLOB_BLOCK_LIST_MALFORMED')

    def _assert_source_unchanged(self, source, plan):
        if _hash_file(source) != (plan['size'], plan['source_sha256'], plan['content_md5']):
            _blocked('BLOB_SOURCE_CHANGED')

    def _verify_readback(self, blob_id, plan, head=None):
        if head is None:
            head = self._head(blob_id)
        if head is None:
            _blocked('BLOB_NOT_COMMITTED')
        sha = _header(head.headers, 'x-ms-meta-sourcesha256')
        uid = _header(head.headers, 'x-ms-meta-uploadid')
        size = _header(head.headers, 'Content-Length')
        etag = _header(head.headers, 'ETag')
        md5 = _header(head.headers, 'Content-MD5')
        if (sha != plan['source_sha256'] or uid != plan['upload_id'] or
                size != str(plan['size']) or md5 != plan['content_md5'] or
                not isinstance(etag,str) or not (etag.startswith('"') and etag.endswith('"'))):
            _blocked('BLOB_EXISTING_CONTENT_CONFLICT')
        _, committed = self._blocklist(blob_id)
        if committed != [(b['id'],b['size']) for b in plan['blocks']]:
            _blocked('BLOB_COMMITTED_BLOCKS_MISMATCH')
        sha_full = hashlib.sha256()
        for block in plan['blocks']:
            start = block['index'] * plan['block_bytes']
            end = start + block['size'] - 1
            r = self._call('GET',blob_id,headers={'x-ms-range':f'bytes={start}-{end}', 'If-Match':etag})
            if (r.status != 206 or _header(r.headers,'Content-Range') != f'bytes {start}-{end}/{plan["size"]}' or
                    len(r.body) != block['size']):
                _blocked('BLOB_READBACK_RANGE_INVALID')
            if hashlib.sha256(r.body).hexdigest() != block['sha256']:
                _blocked('BLOB_READBACK_HASH_MISMATCH')
            sha_full.update(r.body)
        if sha_full.hexdigest() != plan['source_sha256']:
            _blocked('BLOB_READBACK_HASH_MISMATCH')
        second = self._head(blob_id)
        if second is None or _header(second.headers,'ETag') != etag:
            _blocked('BLOB_ETAG_CHANGED_DURING_VERIFY')
        return {'state':'READBACK_SHA256_VERIFIED_OFFLINE_PROTOCOL', 'blob_id':blob_id,
                'source_sha256':plan['source_sha256'], 'size':plan['size'],
                'verified_blocks':len(plan['blocks'])}

    def resume_upload(self, source_path, plan):
        _validate_plan(plan)
        blob_id = plan['blob_id']
        with _file(source_path) as source:
            self._assert_source_unchanged(source,plan)
            head = self._head(blob_id)
            if head is not None:
                result=self._verify_readback(blob_id, plan, head)
                result['state']='ALREADY_COMMITTED_READBACK_VERIFIED_OFFLINE_PROTOCOL'
                return result
            remote, committed = self._blocklist(blob_id)
            if committed:
                _blocked('BLOB_UNEXPECTED_COMMITTED_BLOCKS')
            expected = {b['id']:b['size'] for b in plan['blocks']}
            if any(bid not in expected or expected[bid] != size for bid,size in remote.items()):
                _blocked('BLOB_UNEXPECTED_STAGED_BLOCK')
            staged, skipped = 0,0
            for block in plan['blocks']:
                if block['id'] in remote:
                    skipped += 1
                    continue
                start=block['index']*plan['block_bytes']
                source.seek(start)
                data=source.read(block['size'])
                if (len(data)!=block['size'] or hashlib.sha256(data).hexdigest()!=block['sha256'] or
                        base64.b64encode(hashlib.md5(data,usedforsecurity=False).digest()).decode()!=block['md5']):
                    _blocked('BLOB_SOURCE_CHANGED')
                r=self._call('PUT',blob_id,query='?comp=block&blockid='+quote(block['id'],safe=''),
                             headers={'Content-MD5':block['md5'], 'Content-Type':'application/octet-stream'}, body=data)
                if r.status!=201:
                    _blocked('BLOB_STAGE_NOT_CONFIRMED')
                staged+=1
            self._assert_source_unchanged(source,plan)
            xml=('<?xml version="1.0" encoding="utf-8"?><BlockList>'+''.join(
                '<Uncommitted>'+b['id']+'</Uncommitted>' for b in plan['blocks'])+'</BlockList>').encode('ascii')
            if len(xml)>MAX_XML_BYTES:
                _blocked('BLOB_REQUEST_SIZE_LIMIT')
            try:
                r=self._call('PUT',blob_id,query='?comp=blocklist',body=xml,
                    headers={'Content-Type':'application/xml', 'If-None-Match':'*',
                             'x-ms-blob-content-type':'application/octet-stream',
                             'x-ms-blob-content-md5':plan['content_md5'],
                             'x-ms-meta-sourcesha256':plan['source_sha256'],
                             'x-ms-meta-uploadid':plan['upload_id']})
            except ProtocolBlocked as e:
                if str(e)=='NETWORK_UNAVAILABLE':
                    _blocked('BLOB_COMMIT_OUTCOME_UNKNOWN_RECONCILE_REQUIRED')
                raise
            if r.status!=201:
                _blocked('BLOB_COMMIT_NOT_CONFIRMED')
            result=self._verify_readback(blob_id,plan)
            result.update({'staged_blocks':staged, 'reused_blocks':skipped})
            return result
