"""T146: strict OOXML preview candidate and bounded ZIP admission, offline only.

Content from this parser is UNTRUSTED, cannot be indexed/served/summarized;
PDF and CFB legacy Office are archive-only, never silently extracted. This
reference does not connect to the real T118 API/worker or Azure. Python stdlib.
"""
from __future__ import annotations

from io import BytesIO
from pathlib import PurePosixPath
import hashlib
import posixpath
import re
import stat
import zipfile
import xml.etree.ElementTree as ET

MAX_BYTES = 8 * 1024 * 1024
MAX_XML = 2 * 1024 * 1024
MAX_ITEMS = 512
MAX_ZIP_ITEMS = 2000
MAX_EXPANDED = 64 * 1024 * 1024
MAX_RATIO = 100
MAX_SHARED = 25000
MAX_CELLS = 100000
MAX_SHEETS = 32
MAX_PREVIEW = 5120
_SHA = re.compile(r'[0-9a-f]{64}\Z')
_EXTENSIONS = {'.txt','.md','.docx','.xlsx','.pdf','.doc','.xls','.zip'}
_CT = '{http://schemas.openxmlformats.org/package/2006/content-types}'
_R = '{http://schemas.openxmlformats.org/package/2006/relationships}'
_WR = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
_X = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
_ODREL = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument'
_XREL = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet'
_SHEET_RID = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id'
_MAGIC = bytes.fromhex('d0cf11e0a1b11ae1')
_CONTENT = {
    '.docx': ('word/document.xml','application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml'),
    '.xlsx': ('xl/workbook.xml','application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml'),
}


class ParseHold(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def _result(state, *, sha=None, preview=None, names=(), warning=''):
    return {'state':state, 'source_sha256':sha, 'preview256':preview[:256] if isinstance(preview,str) else None,
            'preview5120':preview[:MAX_PREVIEW] if isinstance(preview,str) else None,
            'member_names':list(names), 'reason':warning,
            'content_authenticated':False,'defender_verified_clean':False,
            'authorization_granted':False,'document_release_authorized':False,
            'search_index_authorized':False,'summarization_authorized':False,
            'document_state':'PENDING_SCAN','release':'NO_GO',
            'real_pdf_parser_available':False,'real_legacy_parser_available':False,
            'azure_environment_verified':False,'evidence_scope':'UNTRUSTED_OFFLINE_PARSER_CANDIDATE'}


def _safe_name(name, *, member=False):
    if (not isinstance(name,str) or not 1<=len(name)<=255
            or any(ord(ch)<32 for ch in name) or '\\' in name or ':' in name
            or name.startswith('/') or name.endswith('/') or '\x00' in name):
        raise ParseHold('HOLD_UNSAFE_NAME')
    parts=name.split('/')
    if any(part in ('','.','..') for part in parts) or (not member and len(parts)!=1):
        raise ParseHold('HOLD_UNSAFE_NAME')
    ext=PurePosixPath(name).suffix.lower()
    if ext not in _EXTENSIONS:
        raise ParseHold('HOLD_UNSUPPORTED_EXTENSION')
    return ext


def _xml(raw):
    if not isinstance(raw,bytes) or not 1<=len(raw)<=MAX_XML:
        raise ParseHold('HOLD_XML_LIMIT')
    if b'<!' in raw.upper() or b'<?' in raw.replace(b'<?xml',b'',1).lower():
        raise ParseHold('HOLD_XML_DIRECTIVE')
    try: return ET.fromstring(raw)
    except (ET.ParseError,ValueError,RecursionError):
        raise ParseHold('HOLD_XML_INVALID') from None


def _archive(data, *, office):
    try: z=zipfile.ZipFile(BytesIO(data),'r')
    except (zipfile.BadZipFile,zipfile.LargeZipFile,EOFError):
        raise ParseHold('HOLD_ZIP_CORRUPT') from None
    infos=z.infolist()
    if len(infos)>(MAX_ITEMS if office else MAX_ZIP_ITEMS):
        z.close();raise ParseHold('HOLD_ZIP_ENTRIES')
    size=0;names=set()
    for info in infos:
        name=info.filename
        # OOXML includes subdirectories but all file names are explicit.
        if (not name or name.startswith('/') or '\\' in name or ':' in name
                or any(part in ('','.','..') for part in name.rstrip('/').split('/'))):
            z.close();raise ParseHold('HOLD_ZIP_PATH')
        norm=name.rstrip('/').casefold()
        if norm in names:
            z.close();raise ParseHold('HOLD_ZIP_DUPLICATE')
        names.add(norm)
        mode=stat.S_IFMT(info.external_attr>>16)
        if mode not in (0,stat.S_IFREG,stat.S_IFDIR):
            z.close();raise ParseHold('HOLD_ZIP_SPECIAL')
        if info.flag_bits & 1:
            z.close();raise ParseHold('HOLD_ZIP_ENCRYPTED')
        if info.compress_type not in (zipfile.ZIP_STORED,zipfile.ZIP_DEFLATED):
            z.close();raise ParseHold('HOLD_ZIP_CODEC')
        if not info.is_dir():
            if info.file_size > MAX_BYTES or (info.file_size>0 and (
                info.compress_size==0 or info.file_size > MAX_RATIO*max(info.compress_size,1))):
                z.close();raise ParseHold('HOLD_ZIP_BOMB')
            size+=info.file_size
            if size>MAX_EXPANDED:
                z.close();raise ParseHold('HOLD_ZIP_EXPANDED')
    return z


def _part(z, name):
    try:
        info=z.getinfo(name)
        if info.file_size>MAX_XML: raise ParseHold('HOLD_XML_LIMIT')
        with z.open(info) as f: raw=f.read(MAX_XML+1)
        return _xml(raw)
    except KeyError:raise ParseHold('HOLD_REQUIRED_PART_MISSING') from None
    except (zipfile.BadZipFile,EOFError,OSError,RuntimeError):
        raise ParseHold('HOLD_ZIP_CRC') from None


def _rels(z,name):
    root=_part(z,name)
    if root.tag!=_R+'Relationships':raise ParseHold('HOLD_RELS_SCHEMA')
    out={}
    for el in root:
        if el.tag!=_R+'Relationship' or set(el.attrib)-{'Id','Type','Target','TargetMode'}:
            raise ParseHold('HOLD_RELS_SCHEMA')
        if el.get('TargetMode')=='External':raise ParseHold('HOLD_EXTERNAL_RELATIONSHIP')
        if el.get('TargetMode') not in (None,'Internal'):
            raise ParseHold('HOLD_RELS_SCHEMA')
        rid=el.get('Id');ty=el.get('Type');target=el.get('Target')
        if (not rid or rid in out or not ty or not target
                or '\\' in target or '?' in target or '#' in target):
            raise ParseHold('HOLD_RELS_SCHEMA')
        out[rid]=(ty,target)
    return out


def _target(base,target):
    if not target or target.startswith('/') or '%' in target or ':' in target:
        raise ParseHold('HOLD_RELATIONSHIP_TARGET')
    result=posixpath.normpath(posixpath.join(base,target))
    if result=='..' or result.startswith('../') or result.startswith('/'):
        raise ParseHold('HOLD_RELATIONSHIP_TARGET')
    return result


def _package(z,ext):
    root=_part(z,'[Content_Types].xml')
    if root.tag!=_CT+'Types': raise ParseHold('HOLD_CONTENT_TYPES')
    overrides={}
    for el in root:
        if el.tag==_CT+'Override':
            name=el.get('PartName');ctype=el.get('ContentType')
            if not name or not name.startswith('/') or not ctype or name in overrides:
                raise ParseHold('HOLD_CONTENT_TYPES')
            overrides[name]=(ctype)
        elif el.tag!=_CT+'Default':raise ParseHold('HOLD_CONTENT_TYPES')
    main,mime=_CONTENT[ext]
    if overrides.get('/'+main)!=mime:raise ParseHold('HOLD_CONTENT_TYPES')
    rootrels=_rels(z,'_rels/.rels')
    roots=[_target('',t) for _,(ty,t) in rootrels.items() if ty==_ODREL]
    if roots!=[main]:raise ParseHold('HOLD_PACKAGE_TARGET')
    # Validate ALL relationship parts: reject external refs even when not used.
    for info in z.infolist():
        if info.filename.endswith('.rels') and info.filename!='_rels/.rels':
            _rels(z,info.filename)
        if (info.filename.lower().endswith(('vbaproject.bin','.exe','.js','.vbs')) or
                '/embeddings/' in '/'+info.filename.lower() or
                '/externallinks/' in '/'+info.filename.lower()):
            raise ParseHold('HOLD_ACTIVE_OR_EXTERNAL_CONTENT')
    return main


def _preview_word(z,main):
    root=_part(z,main)
    if root.tag!=_WR+'document':raise ParseHold('HOLD_DOCX_ROOT')
    body=root.find(_WR+'body')
    if body is None:raise ParseHold('HOLD_DOCX_BODY')
    paragraphs=[];n=0
    for p in body.iter(_WR+'p'):
        text=[]
        for node in p.iter():
            if node.tag==_WR+'t' and node.text:
                text.append(node.text)
            elif node.tag==_WR+'tab':text.append(' ')
        line=''.join(text).strip()
        if line:paragraphs.append(line);n+=len(line)
        if n>MAX_PREVIEW:break
    return ' '.join(' '.join(paragraphs).split())[:MAX_PREVIEW]


def _shared(z):
    if 'xl/sharedStrings.xml' not in z.namelist():return []
    root=_part(z,'xl/sharedStrings.xml')
    if root.tag!=_X+'sst':raise ParseHold('HOLD_XLSX_SHARED_STRINGS')
    strings=[]
    for si in root:
        if si.tag!=_X+'si' or len(strings)>=MAX_SHARED:
            raise ParseHold('HOLD_XLSX_SHARED_STRINGS')
        strings.append(''.join(t.text or '' for t in si.iter(_X+'t')))
    return strings


def _preview_excel(z, main):
    root=_part(z,main)
    if root.tag!=_X+'workbook':raise ParseHold('HOLD_XLSX_WORKBOOK')
    sheets=root.find(_X+'sheets')
    if sheets is None:raise ParseHold('HOLD_XLSX_SHEETS')
    rels=_rels(z,'xl/_rels/workbook.xml.rels')
    wanted=[];seen=set()
    for sheet in sheets:
        if sheet.tag!=_X+'sheet':raise ParseHold('HOLD_XLSX_SHEETS')
        rid=sheet.get(_SHEET_RID)
        if not rid or rid not in rels or rid in seen or rels[rid][0]!=_XREL:
            raise ParseHold('HOLD_XLSX_SHEET_REL')
        seen.add(rid)
        if sheet.get('state','visible') not in ('visible','hidden','veryHidden'):
            raise ParseHold('HOLD_XLSX_SHEET_STATE')
        if sheet.get('state','visible')=='visible':
            target=_target('xl',rels[rid][1])
            if not re.fullmatch(r'xl/worksheets/[^/]+\.xml',target):
                raise ParseHold('HOLD_XLSX_SHEET_REL')
            wanted.append(target)
    if not wanted or len(wanted)>MAX_SHEETS:
        raise ParseHold('HOLD_XLSX_VISIBLE_SHEETS')
    shared=_shared(z)
    parts=[];count=0;length=0
    for name in wanted:
        sheet=_part(z,name)
        if sheet.tag!=_X+'worksheet':raise ParseHold('HOLD_XLSX_SHEET_ROOT')
        for cell in sheet.iter(_X+'c'):
            count+=1
            if count>MAX_CELLS:raise ParseHold('HOLD_XLSX_CELL_LIMIT')
            if cell.find(_X+'f') is not None:continue # do not present stale formula caches
            typ=cell.get('t','n')
            if typ=='e':raise ParseHold('HOLD_XLSX_CELL_ERROR')
            value=None
            if typ=='inlineStr':
                isel=cell.find(_X+'is')
                if isel is not None:value=''.join(t.text or '' for t in isel.iter(_X+'t'))
            elif typ in ('s','n','str','b'):
                v=cell.find(_X+'v')
                if v is not None and v.text is not None:
                    value=v.text
                    if typ=='s':
                        try: i=int(value)
                        except ValueError:raise ParseHold('HOLD_XLSX_SHARED_INDEX') from None
                        if i<0 or i>=len(shared):raise ParseHold('HOLD_XLSX_SHARED_INDEX')
                        value=shared[i]
            else:raise ParseHold('HOLD_XLSX_CELL_TYPE')
            if value:
                parts.append(value);length+=len(value)
                if length>MAX_PREVIEW:break
        if length>MAX_PREVIEW:break
    return ' '.join(' '.join(parts).split())[:MAX_PREVIEW]


def inspect_document(filename, data, *, pinned_sha256):
    """Report offline-only candidate; a positive result NEVER approves content."""
    try:
        ext=_safe_name(filename)
        if not isinstance(data,bytes) or not 0<len(data)<=MAX_BYTES:
            raise ParseHold('HOLD_INPUT_SIZE')
        sha=hashlib.sha256(data).hexdigest()
        if not isinstance(pinned_sha256,str) or not _SHA.fullmatch(pinned_sha256) or sha!=pinned_sha256:
            raise ParseHold('HOLD_SOURCE_DIGEST')
        if ext in ('.txt','.md'):
            try:content=data.decode('utf-8')
            except UnicodeError:raise ParseHold('HOLD_TEXT_ENCODING') from None
            if '\x00' in content:raise ParseHold('HOLD_TEXT_NUL')
            preview=' '.join(content.split())[:MAX_PREVIEW]
            return _result('PARSED_CANDIDATE_UNATTESTED',sha=sha,preview=preview)
        if ext=='.pdf':
            if not data.startswith(b'%PDF-') or b'%%EOF' not in data[-2048:]:
                raise ParseHold('HOLD_PDF_SIGNATURE')
            if b'/Encrypt' in data:raise ParseHold('HOLD_PDF_ENCRYPTED')
            return _result('ARCHIVE_ONLY_NO_PDF_PARSER',sha=sha,warning='PDF text/OCR not implemented')
        if ext in ('.doc','.xls'):
            if len(data)<512 or not data.startswith(_MAGIC):raise ParseHold('HOLD_LEGACY_CFB')
            return _result('ARCHIVE_ONLY_NO_LEGACY_PARSER',sha=sha,warning='CFB structure not fully parsed')
        with _archive(data,office=(ext!='.zip')) as z:
            if ext=='.zip':
                docs=[];leaves=set()
                for info in z.infolist():
                    if info.is_dir():continue
                    leaf=PurePosixPath(info.filename).name
                    child_ext=_safe_name(leaf)
                    if child_ext=='.zip':raise ParseHold('HOLD_ZIP_NESTED')
                    if leaf.casefold() in leaves:raise ParseHold('HOLD_ZIP_DUPLICATE_LEAF')
                    leaves.add(leaf.casefold())
                    try:
                        with z.open(info) as f:raw=f.read(MAX_BYTES+1)
                    except (zipfile.BadZipFile,OSError,EOFError,RuntimeError):
                        raise ParseHold('HOLD_ZIP_CRC') from None
                    if len(raw)>MAX_BYTES:raise ParseHold('HOLD_ZIP_BOMB')
                    result=inspect_document(leaf,raw,pinned_sha256=hashlib.sha256(raw).hexdigest())
                    if result['state'].startswith('HOLD_'):raise ParseHold('HOLD_ZIP_CHILD_INVALID')
                    docs.append(leaf)
                if not docs:raise ParseHold('HOLD_ZIP_EMPTY')
                return _result('ZIP_VALIDATED_CANDIDATE_UNATTESTED',sha=sha,names=docs,
                               warning='ZIP children not released or indexed')
            main=_package(z,ext)
            preview=_preview_word(z,main) if ext=='.docx' else _preview_excel(z,main)
            return _result('PARSED_CANDIDATE_UNATTESTED',sha=sha,preview=preview,
                           warning='XML preview is not Defender-cleared')
    except ParseHold as e:
        return _result(e.code,warning='fail-closed parser preflight')
    except (zipfile.BadZipFile,zipfile.LargeZipFile,EOFError,OSError,RuntimeError,OverflowError,ET.ParseError):
        return _result('HOLD_INVALID_CONTAINER',warning='fail-closed parser exception')