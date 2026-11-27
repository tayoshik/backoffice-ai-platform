"""T146 realistic, stdlib-only OOXML/ZIP/PDF/CFB fixture and adversarial tests.

No real user documents; no Azure, no malware scanner, no authentic clearance.
"""
from __future__ import annotations

import hashlib
import io
import unittest
import zipfile
from unittest.mock import patch
from boai import format_parse_gate as p

NSCT='http://schemas.openxmlformats.org/package/2006/content-types'
NSR='http://schemas.openxmlformats.org/package/2006/relationships'
W='http://schemas.openxmlformats.org/wordprocessingml/2006/main'
X='http://schemas.openxmlformats.org/spreadsheetml/2006/main'
OFFICE='http://schemas.openxmlformats.org/officeDocument/2006/relationships'

def zmake(parts, compression=zipfile.ZIP_STORED):
    f=io.BytesIO()
    with zipfile.ZipFile(f,'w',compression=compression) as z:
        for name,raw in parts:
            zi=zipfile.ZipInfo(name,(2024,1,1,0,0,0));zi.compress_type=compression
            z.writestr(zi,raw.encode() if isinstance(raw,str) else raw)
    return f.getvalue()

def content_types(main,ctype):
    return f'<Types xmlns="{NSCT}"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/{main}" ContentType="{ctype}"/></Types>'

def rootrels(main):
    return f'<Relationships xmlns="{NSR}"><Relationship Id="rIdOffice" Type="{OFFICE}/officeDocument" Target="{main}"/></Relationships>'

def word(body='A real OOXML paragraph'):
    return (f'<w:document xmlns:w="{W}"><w:body><w:p><w:r><w:t>{body}</w:t></w:r></w:p></w:body></w:document>')

def docx(*,body=None,mutations=()):
    main='word/document.xml';ctype='application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml'
    fields=[('[Content_Types].xml',content_types(main,ctype)),('_rels/.rels',rootrels(main)),
        (main,word() if body is None else body)]
    for mode,name,value in mutations:
        if mode=='remove':fields=[x for x in fields if x[0]!=name]
        elif mode=='replace':fields=[(n,value if n==name else v) for n,v in fields]
        elif mode=='add':fields.append((name,value))
    return zmake(fields)

def xlsx(*,sheet=None,shared=None,hidden=False,mutations=()):
    main='xl/workbook.xml';ctype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml'
    workbook=(f'<workbook xmlns="{X}" xmlns:r="{OFFICE}"><sheets>'
              f'<sheet name="Budget" sheetId="1" r:id="rSheet1" state="{"hidden" if hidden else "visible"}"/>'
              f'</sheets></workbook>')
    rels=f'<Relationships xmlns="{NSR}"><Relationship Id="rSheet1" Type="{OFFICE}/worksheet" Target="worksheets/sheet1.xml"/></Relationships>'
    worksheet=(f'<worksheet xmlns="{X}"><sheetData><row r="1">'
               f'<c r="A1" t="s"><v>0</v></c><c r="B1" t="inlineStr"><is><t>Approved</t></is></c>'
               f'<c r="C1" t="n"><v>42</v></c></row></sheetData></worksheet>')
    strings=f'<sst xmlns="{X}"><si><t>Budget</t></si></sst>'
    fields=[('[Content_Types].xml',content_types(main,ctype)),('_rels/.rels',rootrels(main)),
        (main,workbook),('xl/_rels/workbook.xml.rels',rels),
        ('xl/worksheets/sheet1.xml', worksheet if sheet is None else sheet),
        ('xl/sharedStrings.xml',strings if shared is None else shared)]
    for mode,name,value in mutations:
        if mode=='remove':fields=[x for x in fields if x[0]!=name]
        elif mode=='replace':fields=[(n,value if n==name else v) for n,v in fields]
        elif mode=='add':fields.append((name,value))
    return zmake(fields)

def check(name,data,pin=None):
    return p.inspect_document(name,data,pinned_sha256=pin or hashlib.sha256(data).hexdigest())

class FormatGateTests(unittest.TestCase):
    def valid(self,name,data,expected):
        r=check(name,data)
        self.assertEqual(r['state'],expected,r)
        self.deny(r)
        return r
    def deny(self,r):
        self.assertEqual(r['document_state'],'PENDING_SCAN')
        self.assertEqual(r['release'],'NO_GO')
        for key in ('authorization_granted','document_release_authorized',
                    'search_index_authorized','summarization_authorized',
                    'defender_verified_clean','content_authenticated',
                    'azure_environment_verified'):
            self.assertIs(r[key],False)
    def bad(self,name,data,expected):
        r=check(name,data)
        self.assertEqual(r['state'],expected,r)
        self.deny(r)
        self.assertIsNone(r['preview5120'])
    def test_001_real_ooxml_word_xml(self):
        self.assertIn('OOXML',self.valid('contract.docx',docx(),'PARSED_CANDIDATE_UNATTESTED')['preview5120'])
    def test_002_real_ooxml_excel_sheet_relation(self):
        preview=self.valid('budget.xlsx',xlsx(),'PARSED_CANDIDATE_UNATTESTED')['preview5120']
        for item in ('Budget','Approved','42'):self.assertIn(item,preview)
    def test_003_pdf_archive_only(self):
        self.valid('q.pdf',b'%PDF-1.7\n1 0 obj\n<< /Type /Catalog >>\nendobj\n%%EOF','ARCHIVE_ONLY_NO_PDF_PARSER')
    def test_004_pdf_encrypted_refused(self):
        self.bad('q.pdf',b'%PDF-1.7\n/Encrypt 2 0 R\n%%EOF','HOLD_PDF_ENCRYPTED')
    def test_005_invalid_pdf(self):self.bad('q.pdf',b'not a pdf','HOLD_PDF_SIGNATURE')
    def test_006_old_doc_archive_only(self):
        self.valid('legacy.doc',p._MAGIC+b'\x00'*600,'ARCHIVE_ONLY_NO_LEGACY_PARSER')
    def test_007_old_xls_archive_only(self):
        self.valid('legacy.xls',p._MAGIC+b'\x00'*600,'ARCHIVE_ONLY_NO_LEGACY_PARSER')
    def test_008_old_cfb_truncated(self):
        self.bad('legacy.xls',p._MAGIC+b'abc','HOLD_LEGACY_CFB')
    def test_009_text_unicode_preview(self):
        self.assertIn('\\u8981\\u7d04',self.valid('note.txt','\\u8981\\u7d04 \\u30e1\\u30e2'.encode(),'PARSED_CANDIDATE_UNATTESTED')['preview5120'])
    def test_010_md_utf8(self):
        self.valid('policy.md',b'# Policy','PARSED_CANDIDATE_UNATTESTED')
    def test_011_zip_valid_mixed(self):
        data=zmake([('notes.txt','plaintext'),('doc.docx',docx()),('ledger.xlsx',xlsx()),('original.pdf',b'%PDF-1.7\n%%EOF')])
        r=self.valid('records.zip',data,'ZIP_VALIDATED_CANDIDATE_UNATTESTED')
        self.assertEqual(r['member_names'],['notes.txt','doc.docx','ledger.xlsx','original.pdf'])
    def test_012_source_pin_mismatch(self):
        r=p.inspect_document('x.docx',docx(),pinned_sha256='f'*64)
        self.assertEqual(r['state'],'HOLD_SOURCE_DIGEST');self.deny(r)
    def test_013_digest_uppercase_denied(self):
        self.assertEqual(p.inspect_document('x.txt',b'x',pinned_sha256='F'*64)['state'],'HOLD_SOURCE_DIGEST')
    def test_014_empty(self):self.bad('x.txt',b'','HOLD_INPUT_SIZE')
    def test_015_binary_text(self):self.bad('x.txt',b'\xff','HOLD_TEXT_ENCODING')
    def test_016_nul_text(self):self.bad('x.txt',b'A\x00B','HOLD_TEXT_NUL')
    def test_017_zip_member_traversal(self):
        self.bad('archive.zip',zmake([('../outside.txt','bad')]),'HOLD_ZIP_PATH')
    def test_018_zip_nested(self):
        self.bad('archive.zip',zmake([('inner.zip',zmake([('a.txt','a')]))]),'HOLD_ZIP_NESTED')
    def test_019_zip_duplicate_leaf(self):
        self.bad('archive.zip',zmake([('x/a.txt','a'),('y/A.TXT','b')]),'HOLD_ZIP_DUPLICATE_LEAF')
    def test_020_zip_atomic_invalid_child(self):
        self.bad('archive.zip',zmake([('a.txt','okay'),('broken.docx',b'notzip')]),'HOLD_ZIP_CHILD_INVALID')
    def test_021_zip_empty(self):self.bad('archive.zip',zmake([]),'HOLD_ZIP_EMPTY')
    def test_022_ooxml_external_rel(self):
        evil=f'<Relationships xmlns="{NSR}"><Relationship Id="rIdOffice" Type="{OFFICE}/officeDocument" Target="http://evil.invalid/a" TargetMode="External"/></Relationships>'
        self.bad('x.docx',docx(mutations=(('replace','_rels/.rels',evil),)),'HOLD_EXTERNAL_RELATIONSHIP')
    def test_023_docx_entity(self):
        self.bad('x.docx',docx(body='<!DOCTYPE d [<!ENTITY x "bad">]><document/>'),'HOLD_XML_DIRECTIVE')
    def test_024_wrong_content_type(self):
        self.bad('x.docx',docx(mutations=(('replace','[Content_Types].xml','<Types/>'),)),'HOLD_CONTENT_TYPES')
    def test_025_wrong_package_target(self):
        self.bad('x.docx',docx(mutations=(('replace','_rels/.rels',rootrels('evil.xml')),)),'HOLD_PACKAGE_TARGET')
    def test_026_missing_docx_main(self):
        self.bad('x.docx',docx(mutations=(('remove','word/document.xml',None),)),'HOLD_REQUIRED_PART_MISSING')
    def test_027_empty_word_body(self):
        self.bad('x.docx',docx(body=f'<w:document xmlns:w="{W}"/>'),'HOLD_DOCX_BODY')
    def test_028_empty_visible_sheets(self):
        self.bad('x.xlsx',xlsx(hidden=True),'HOLD_XLSX_VISIBLE_SHEETS')
    def test_029_excel_negative_shared_index(self):
        sheet=f'<worksheet xmlns="{X}"><sheetData><row><c t="s"><v>-1</v></c></row></sheetData></worksheet>'
        self.bad('x.xlsx',xlsx(sheet=sheet),'HOLD_XLSX_SHARED_INDEX')
    def test_030_excel_huge_shared_index(self):
        sheet=f'<worksheet xmlns="{X}"><sheetData><row><c t="s"><v>9999</v></c></row></sheetData></worksheet>'
        self.bad('x.xlsx',xlsx(sheet=sheet),'HOLD_XLSX_SHARED_INDEX')
    def test_031_excel_error_cell(self):
        sheet=f'<worksheet xmlns="{X}"><sheetData><row><c t="e"><v>#DIV/0!</v></c></row></sheetData></worksheet>'
        self.bad('x.xlsx',xlsx(sheet=sheet),'HOLD_XLSX_CELL_ERROR')
    def test_032_excel_formula_cache_not_reused(self):
        sheet=f'<worksheet xmlns="{X}"><sheetData><row><c r="A1" t="str"><f>HYPERLINK("http://bad")</f><v>OLD CACHE</v></c><c t="inlineStr"><is><t>Safe</t></is></c></row></sheetData></worksheet>'
        r=self.valid('x.xlsx',xlsx(sheet=sheet),'PARSED_CANDIDATE_UNATTESTED')
        self.assertIn('Safe',r['preview5120']);self.assertNotIn('OLD',r['preview5120'])
    def test_033_xlsx_missing_rels(self):
        self.bad('x.xlsx',xlsx(mutations=(('remove','xl/_rels/workbook.xml.rels',None),)),'HOLD_REQUIRED_PART_MISSING')
    def test_034_xlsx_wrong_relationship(self):
        rel=f'<Relationships xmlns="{NSR}"><Relationship Id="rSheet1" Type="{OFFICE}/externalLink" Target="worksheets/sheet1.xml"/></Relationships>'
        self.bad('x.xlsx',xlsx(mutations=(('replace','xl/_rels/workbook.xml.rels',rel),)),'HOLD_XLSX_SHEET_REL')
    def test_035_macro_in_docx(self):
        self.bad('x.docx',docx(mutations=(('add','word/vbaProject.bin',b'x'),)),'HOLD_ACTIVE_OR_EXTERNAL_CONTENT')
    def test_036_embedded_object_in_docx(self):
        self.bad('x.docx',docx(mutations=(('add','word/embeddings/oleObject1.bin',b'x'),)),'HOLD_ACTIVE_OR_EXTERNAL_CONTENT')
    def test_037_bzip2_zip_denied(self):
        self.bad('x.zip',zmake([('a.txt','ok')],zipfile.ZIP_BZIP2),'HOLD_ZIP_CODEC')
    def test_038_zip_symlink_denied(self):
        b=io.BytesIO()
        with zipfile.ZipFile(b,'w') as z:
            e=zipfile.ZipInfo('secret.txt');e.create_system=3;e.external_attr=0o120777<<16
            z.writestr(e,'../secrets')
        self.bad('x.zip',b.getvalue(),'HOLD_ZIP_SPECIAL')
    def test_039_zip_case_insensitive_duplicate(self):
        self.bad('x.zip',zmake([('a.txt','a'),('A.TXT','b')]),'HOLD_ZIP_DUPLICATE')
    def test_040_zip_bomb_ratio(self):
        self.bad('x.zip',zmake([('a.txt','A'*40000)],zipfile.ZIP_DEFLATED),'HOLD_ZIP_BOMB')
    def test_041_no_public_access_after_virus_fake(self):
        raw=docx(body=word('No threats found'))
        r=self.valid('x.docx',raw,'PARSED_CANDIDATE_UNATTESTED')
        self.assertIs(r['document_release_authorized'],False)
    def test_042_truncated_zip_reject(self):
        raw=docx();r=check('x.docx',raw[:80]);self.assertTrue(r['state'].startswith('HOLD_'))
    def test_043_xlsx_unknown_cell_type(self):
        sheet=f'<worksheet xmlns="{X}"><sheetData><row><c t="mystery"><v>1</v></c></row></sheetData></worksheet>'
        self.bad('x.xlsx',xlsx(sheet=sheet),'HOLD_XLSX_CELL_TYPE')
    def test_044_xml_complex_directive_rejected(self):
        self.bad('x.docx',docx(body='<!-- hidden --><w:document/>'),'HOLD_XML_DIRECTIVE')
    def test_045_no_nested_archives_in_success(self):
        r=self.valid('x.zip',zmake([('notes.md','#good')]),'ZIP_VALIDATED_CANDIDATE_UNATTESTED')
        self.assertEqual(r['member_names'],['notes.md'])
    def test_046_casefold_extension(self):
        self.valid('REPORT.DOCX',docx(),'PARSED_CANDIDATE_UNATTESTED')
    def test_047_ooxml_zero_sheet_fails(self):
        workbook=f'<workbook xmlns="{X}" xmlns:r="{OFFICE}"><sheets/></workbook>'
        self.bad('x.xlsx',xlsx(mutations=(('replace','xl/workbook.xml',workbook),)),'HOLD_XLSX_VISIBLE_SHEETS')
    def test_048_docx_no_preview_content(self):
        r=self.valid('x.docx',docx(body=word('')),'PARSED_CANDIDATE_UNATTESTED')
        self.assertEqual(r['preview5120'],'')
    def test_049_zip_crc_mutation(self):
        raw=bytearray(zmake([('a.txt','SOME CONTENT FOR CRC')]))
        i=raw.find(b'SOME');self.assertNotEqual(i,-1)
        raw[i]=ord('X')
        self.bad('x.zip',bytes(raw),'HOLD_ZIP_CRC')
    def test_050_mixed_package_traversal(self):
        self.bad('x.docx',docx(mutations=(('add','../evil.xml',b'<z/>'),)),'HOLD_ZIP_PATH')

# Individually reported mutation tests: different identities/path components
_BAD_FILENAMES=['../bad.docx','sub/doc.docx','doc\\x.docx','a:b.docx','',
                'ab\x00cd.docx','bad\r.docx',' bad'+'x'*252+'.docx',
                '/root.docx','a//doc.docx','a/../b.docx','a/.docx',
                'bad.exe','hello.json','noextension','../../secret.pdf',
                'C:docx','x\n.docx','x\t.docx','\x01x.docx']
for i,name in enumerate(_BAD_FILENAMES,1):
    def fn(self,name=name):
        r=check(name,docx());self.assertTrue(r['state'].startswith('HOLD_'));self.deny(r)
    setattr(FormatGateTests,f'test_name_mutation_{i:02d}',fn)

_ZIP_BAD_NAMES=['../a.txt','/a.txt','a/../b.txt','a/./b.txt','a\\bad.txt',
                'C:/a.txt','a//b.txt','a/../../z.md','a:1.txt','bad\x00name.txt']
for i,name in enumerate(_ZIP_BAD_NAMES,1):
    def fn(self,name=name):
        r=check('in.zip',zmake([(name,'data')]))
        self.assertTrue(r['state'].startswith('HOLD_'),r);self.deny(r)
    setattr(FormatGateTests,f'test_zip_path_mutation_{i:02d}',fn)

# Distinct digest substitution cases, no synthetic auth claim can bypass them.
for i,ch in enumerate('abcdef0123456789',1):
    def fn(self,ch=ch):
        raw=docx();r=p.inspect_document('x.docx',raw,pinned_sha256=ch*64)
        self.assertEqual(r['state'],'HOLD_SOURCE_DIGEST');self.deny(r)
    setattr(FormatGateTests,f'test_digest_mutation_{i:02d}',fn)

if __name__=='__main__':unittest.main()