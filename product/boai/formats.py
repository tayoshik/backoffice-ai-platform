"""T118: bounded stdlib-only document format admission and preview extraction.

SECURITY / SCOPE: local synthetic prototype, never malware-cleared; do not
use these checks as approval to expose untrusted content to enterprise systems.
PDF and legacy Office are ARCHIVE-ONLY until a reviewed parser is available.
"""
from __future__ import annotations

import io
import re
import stat
import zipfile
import xml.etree.ElementTree as ET
from pathlib import PurePosixPath

TEXT_SUFFIXES = {'.txt', '.md'}
XML_OFFICE_SUFFIXES = {'.docx', '.xlsx'}
ARCHIVE_ONLY_SUFFIXES = {'.pdf', '.doc', '.xls'}
DOCUMENT_SUFFIXES = TEXT_SUFFIXES | XML_OFFICE_SUFFIXES | ARCHIVE_ONLY_SUFFIXES
SUFFIXES = DOCUMENT_SUFFIXES | {'.zip'}
MAX_DOCUMENT_BYTES = 8 * 1024 * 1024
MAX_ZIP_BYTES = 8 * 1024 * 1024
MAX_ZIP_EXPANDED = 64 * 1024 * 1024
MAX_ZIP_ENTRIES = 2000
MAX_PACKAGE_XML_BYTES = 2 * 1024 * 1024
MAX_PACKAGE_FILES = 512
MAX_COMPRESSION_RATIO = 100
CFB_MAGIC = bytes.fromhex('d0cf11e0a1b11ae1')


class FormatError(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def suffix(filename):
    if not isinstance(filename, str) or not filename:
        raise FormatError('UNSAFE_FILENAME')
    if (len(filename) > 120 or filename.strip() != filename or
        filename in ('.', '..') or any(ord(c) < 32 for c in filename) or
        '\\' in filename or '/' in filename or ':' in filename):
        raise FormatError('UNSAFE_FILENAME')
    ext = PurePosixPath(filename).suffix.lower()
    if ext not in SUFFIXES:
        raise FormatError('UNSUPPORTED_DOCUMENT_FORMAT')
    return ext


def _check_zipinfo(info):
    name = info.filename
    if not name or '\\' in name or name.startswith(('/', '\\')) or re.match(r'^[a-zA-Z]:', name):
        raise FormatError('ZIP_UNSAFE_PATH')
    pieces = name.rstrip('/').split('/')
    if any(p in ('', '.', '..') for p in pieces):
        raise FormatError('ZIP_UNSAFE_PATH')
    mode = info.external_attr >> 16
    if stat.S_IFMT(mode) not in (0, stat.S_IFREG, stat.S_IFDIR):
        raise FormatError('ZIP_SPECIAL_FILE_REJECTED')
    if info.flag_bits & 0x1:
        raise FormatError('ZIP_ENCRYPTED_NOT_SUPPORTED')
    if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
        raise FormatError('ZIP_UNSUPPORTED_COMPRESSION')
    if info.file_size > MAX_DOCUMENT_BYTES:
        raise FormatError('ZIP_MEMBER_TOO_LARGE')
    if info.file_size and (info.compress_size == 0 or info.file_size > MAX_COMPRESSION_RATIO * max(1, info.compress_size)):
        raise FormatError('ZIP_COMPRESSION_RATIO_EXCEEDED')


def _safe_zip(data, *, package=False):
    if not isinstance(data, bytes):
        raise FormatError('INVALID_BINARY_CONTENT')
    if len(data) > MAX_ZIP_BYTES or not data:
        raise FormatError('ARCHIVE_TOO_LARGE')
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
        items = archive.infolist()
        if len(items) > (MAX_PACKAGE_FILES if package else MAX_ZIP_ENTRIES):
            raise FormatError('ZIP_TOO_MANY_MEMBERS')
        total = 0
        seen = set()
        for info in items:
            _check_zipinfo(info)
            normalized = info.filename.rstrip('/').casefold()
            if normalized in seen:
                raise FormatError('ZIP_DUPLICATE_PATH')
            seen.add(normalized)
            if not info.is_dir():
                total += info.file_size
                if total > MAX_ZIP_EXPANDED:
                    raise FormatError('ZIP_EXPANSION_LIMIT')
        return archive
    except (zipfile.BadZipFile, zipfile.LargeZipFile, EOFError) as exc:
        raise FormatError('MALFORMED_ZIP') from exc


def _bounded_read(archive, info, limit):
    try:
        with archive.open(info) as stream:
            raw = stream.read(limit + 1)
        if len(raw) > limit:
            raise FormatError('ZIP_MEMBER_TOO_LARGE')
        return raw
    except (zipfile.BadZipFile, RuntimeError, EOFError, OSError) as exc:
        raise FormatError('ZIP_MEMBER_CORRUPT') from exc


def _xml(raw):
    if b'<!DOCTYPE' in raw.upper() or b'<!ENTITY' in raw.upper():
        raise FormatError('OFFICE_XML_ENTITY_REJECTED')
    try:
        return ET.fromstring(raw)
    except ET.ParseError as exc:
        raise FormatError('OFFICE_XML_INVALID') from exc


def _office_zip(data, filename):
    archive = _safe_zip(data, package=True)
    names = {i.filename: i for i in archive.infolist()}
    main = 'word/document.xml' if suffix(filename) == '.docx' else 'xl/workbook.xml'
    if '[Content_Types].xml' not in names or main not in names:
        raise FormatError('OFFICE_PACKAGE_MISSING_PARTS')
    for name in ('[Content_Types].xml', main):
        if names[name].file_size > MAX_PACKAGE_XML_BYTES:
            raise FormatError('OFFICE_XML_TOO_LARGE')
        _xml(_bounded_read(archive, names[name], MAX_PACKAGE_XML_BYTES))
    if any(name.lower().endswith(('vbaproject.bin', '.exe', '.js', '.vbs')) for name in names):
        raise FormatError('OFFICE_EMBEDDED_ACTIVE_CONTENT')
    return archive


def validate_document(filename, data):
    ext = suffix(filename)
    if ext == '.zip':
        raise FormatError('ARCHIVE_REQUIRES_EXPANSION')
    if not isinstance(data, bytes) or not data or len(data) > MAX_DOCUMENT_BYTES:
        raise FormatError('DOCUMENT_SIZE_OR_CONTENT_INVALID')
    if ext in TEXT_SUFFIXES:
        try:
            value = data.decode('utf-8')
        except UnicodeError as exc:
            raise FormatError('TEXT_NOT_UTF8') from exc
        if '\x00' in value:
            raise FormatError('TEXT_NUL_REJECTED')
    elif ext == '.pdf':
        if not data.startswith(b'%PDF-') or b'%%EOF' not in data[-2048:]:
            raise FormatError('INVALID_PDF_SIGNATURE')
    elif ext in ('.doc', '.xls'):
        if not data.startswith(CFB_MAGIC):
            raise FormatError('INVALID_LEGACY_OFFICE_SIGNATURE')
    else:
        with _office_zip(data, filename):
            pass
    return ext


def expand_upload_zip(data):
    """All-or-nothing bounded expansion to individual supported document files."""
    with _safe_zip(data) as archive:
        members = []
        seen_leaf = set()
        for info in archive.infolist():
            if info.is_dir():
                continue
            leaf = PurePosixPath(info.filename).name
            ext = suffix(leaf)
            if ext == '.zip':
                raise FormatError('ZIP_NESTING_NOT_SUPPORTED')
            if leaf.casefold() in seen_leaf:
                raise FormatError('ZIP_DUPLICATE_BASENAME')
            seen_leaf.add(leaf.casefold())
            raw = _bounded_read(archive, info, MAX_DOCUMENT_BYTES)
            validate_document(leaf, raw)
            members.append((info.filename, leaf, raw))
        if not members:
            raise FormatError('ZIP_NO_DOCUMENTS')
    return members


def extract_preview(filename, data):
    """(preview256, preview5120, has_text) with deliberate parser limits."""
    ext = validate_document(filename, data)
    if ext in ARCHIVE_ONLY_SUFFIXES:
        return None, None, False
    if ext in XML_OFFICE_SUFFIXES:
        # T147: fail closed before publishing any local OOXML text preview.
        # Exact OOXML relationships, visible sheets and active-content checks
        # are performed by the T146 parser. This is NEVER Defender clearance.
        import hashlib
        from .format_parse_gate import inspect_document
        candidate=inspect_document(filename,data,pinned_sha256=hashlib.sha256(data).hexdigest())
        if candidate['state'] != 'PARSED_CANDIDATE_UNATTESTED':
            raise FormatError('OFFICE_STRICT_'+candidate['state'])
        return candidate['preview256'],candidate['preview5120'],True
    if ext in TEXT_SUFFIXES:
        content = data.decode('utf-8')
    else:
        with _office_zip(data, filename) as archive:
            infos = {i.filename:i for i in archive.infolist()}
            parts = []
            budget = 5120
            if ext == '.docx':
                root = _xml(_bounded_read(archive, infos['word/document.xml'], MAX_PACKAGE_XML_BYTES))
                ns = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
                for node in root.iter():
                    if node.tag == ns + 't' and node.text:
                        parts.append(node.text)
                    if len(' '.join(parts)) >= budget:
                        break
            else:
                shared = []
                if 'xl/sharedStrings.xml' in infos:
                    root = _xml(_bounded_read(archive, infos['xl/sharedStrings.xml'], MAX_PACKAGE_XML_BYTES))
                    ns = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
                    for si in root.iter(ns+'si'):
                        shared.append(''.join(t.text or '' for t in si.iter(ns+'t')))
                ns = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
                sheets = [name for name in infos if re.fullmatch(r'xl/worksheets/sheet[0-9]+\.xml',name)]
                if not sheets:
                    raise FormatError('XLSX_SHEET_MISSING')
                for name in sorted(sheets)[:32]:
                    root=_xml(_bounded_read(archive,infos[name],MAX_PACKAGE_XML_BYTES))
                    for cell in root.iter(ns+'c'):
                        # Formula caches are stale/unauthenticated and must never
                        # be presented as extracted document text.
                        if cell.find(ns+'f') is not None:
                            continue
                        if cell.get('t') == 'e':
                            raise FormatError('XLSX_CELL_ERROR')
                        v=cell.find(ns+'v')
                        if cell.get('t') == 'inlineStr':
                            value=''.join(t.text or '' for t in cell.iter(ns+'t'))
                        elif v is not None and v.text is not None:
                            if cell.get('t') == 's':
                                try: index=int(v.text)
                                except ValueError: raise FormatError('XLSX_SHARED_STRING_INVALID') from None
                                if index < 0 or index >= len(shared):
                                    raise FormatError('XLSX_SHARED_STRING_INVALID')
                                value=shared[index]
                            else: value=v.text
                        else: continue
                        parts.append(value)
                        if len(' '.join(parts)) >= budget: break
                    if len(' '.join(parts)) >= budget: break
            content = ' '.join(parts)
    content = ' '.join(content.split())
    return content[:256], content[:5120], True
