"""T118 stdlib parser / bounded ZIP extraction unit + SQLite integration tests.
No real documents or Azure, only synthetic fixtures constructed in memory.
"""
import io
import struct
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from boai import bulk, core, formats


def zmake(files, compression=zipfile.ZIP_DEFLATED):
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,'w',compression=compression) as z:
        for name,body in files:
            # ZIP members' default local timestamps change every two seconds.
            # Stable fixture bytes are required to test idempotent *replay*,
            # rather than spuriously reporting a new archive as a conflict.
            entry=zipfile.ZipInfo(name,date_time=(2024,1,1,0,0,0))
            entry.compress_type=compression
            z.writestr(entry,body)
    return buf.getvalue()



def docx(body='Legal contract for review'):
    ns='http://schemas.openxmlformats.org/wordprocessingml/2006/main'
    office='http://schemas.openxmlformats.org/officeDocument/2006/relationships'
    pkg='http://schemas.openxmlformats.org/package/2006/relationships'
    ct='http://schemas.openxmlformats.org/package/2006/content-types'
    xml=(f'<w:document xmlns:w="{ns}"><w:body><w:p><w:r>'
         f'<w:t>{body}</w:t></w:r></w:p></w:body></w:document>')
    types=(f'<Types xmlns="{ct}"><Override PartName="/word/document.xml" '
           'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
    rels=(f'<Relationships xmlns="{pkg}"><Relationship Id="rMain" '
          f'Type="{office}/officeDocument" Target="word/document.xml"/></Relationships>')
    return zmake([('[Content_Types].xml',types),('_rels/.rels',rels),
                  ('word/document.xml',xml)])


def xlsx():
    ns='http://schemas.openxmlformats.org/spreadsheetml/2006/main'
    office='http://schemas.openxmlformats.org/officeDocument/2006/relationships'
    pkg='http://schemas.openxmlformats.org/package/2006/relationships'
    ct='http://schemas.openxmlformats.org/package/2006/content-types'
    types=(f'<Types xmlns="{ct}"><Override PartName="/xl/workbook.xml" '
           'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/></Types>')
    rootrels=(f'<Relationships xmlns="{pkg}"><Relationship Id="rMain" '
              f'Type="{office}/officeDocument" Target="xl/workbook.xml"/></Relationships>')
    workbook=(f'<workbook xmlns="{ns}" xmlns:r="{office}"><sheets>'
              '<sheet name="Budget" sheetId="1" r:id="rSheet1"/></sheets></workbook>')
    sheetrels=(f'<Relationships xmlns="{pkg}"><Relationship Id="rSheet1" '
               f'Type="{office}/worksheet" Target="worksheets/sheet1.xml"/></Relationships>')
    sheet=(f'<worksheet xmlns="{ns}"><sheetData><row r="1">'
           '<c r="A1" t="s"><v>0</v></c><c r="B1" t="inlineStr"><is><t>Approved</t></is></c>'
           '<c r="C1"><v>42</v></c></row></sheetData></worksheet>')
    strings=f'<sst xmlns="{ns}"><si><t>Budget</t></si></sst>'
    return zmake([('[Content_Types].xml',types),('_rels/.rels',rootrels),
                  ('xl/workbook.xml',workbook),('xl/_rels/workbook.xml.rels',sheetrels),
                  ('xl/worksheets/sheet1.xml',sheet),('xl/sharedStrings.xml',strings)])


class FormatTests(unittest.TestCase):
    def assert_bad(self, name, content, expected):
        with self.assertRaises(formats.FormatError) as e:formats.validate_document(name,content)
        self.assertEqual(e.exception.code,expected)

    def test_00_zip_fixture_has_stable_bytes_and_timestamp(self):
        first=zmake([('a.txt','a123'),('b.txt','b123')])
        second=zmake([('a.txt','a123'),('b.txt','b123')])
        self.assertEqual(first,second)
        with zipfile.ZipFile(io.BytesIO(first)) as archive:
            self.assertTrue(all(x.date_time==(2024,1,1,0,0,0) for x in archive.infolist()))

    def test_01_docx_preview(self):
        data=docx()
        self.assertEqual(formats.validate_document('contract.docx',data),'.docx')
        self.assertIn('Legal contract',formats.extract_preview('contract.docx',data)[1])

    def test_02_xlsx_shared_inline_numeric(self):
        p=formats.extract_preview('finance.xlsx',xlsx())
        self.assertTrue(p[2]);self.assertIn('Budget',p[1]);self.assertIn('Approved',p[1]);self.assertIn('42',p[1])

    def test_03_pdf_is_archive_only(self):
        self.assertEqual(formats.extract_preview('agenda.pdf',b'%PDF-1.4\nbody\n%%EOF'),(None,None,False))

    def test_04_doc_xls_legacy_binary_archival_only(self):
        for ext in ('.doc','.xls'):
            self.assertEqual(formats.extract_preview('historic'+ext,formats.CFB_MAGIC+b'example'),(None,None,False))

    def test_05_reject_invalid_pdf(self):self.assert_bad('evil.pdf',b'not a PDF','INVALID_PDF_SIGNATURE')
    def test_06_reject_legacy_wrong_signature(self):self.assert_bad('evil.xls',b'fake','INVALID_LEGACY_OFFICE_SIGNATURE')
    def test_07_reject_text_nul(self):self.assert_bad('notes.txt',b'nul\x00here','TEXT_NUL_REJECTED')
    def test_08_reject_invalid_utf8(self):self.assert_bad('notes.txt',b'\xff\xfe','TEXT_NOT_UTF8')
    def test_09_reject_unsafe_filename(self):self.assert_bad('../doc.pdf',b'%PDF-1.4\n%%EOF','UNSAFE_FILENAME')
    def test_10_reject_extension(self):self.assert_bad('dropper.exe',b'fake','UNSUPPORTED_DOCUMENT_FORMAT')
    def test_11_reject_fake_docx(self):self.assert_bad('fake.docx',b'PKbad','MALFORMED_ZIP')
    def test_12_reject_xml_entity(self):
        data=zmake([('[Content_Types].xml','<Types/>'),('word/document.xml','<!DOCTYPE lol><document/>')])
        self.assert_bad('bad.docx',data,'OFFICE_XML_ENTITY_REJECTED')
    def test_13_reject_embedded_active_content(self):
        data=zmake([('[Content_Types].xml','<Types/>'),('word/document.xml','<document/>'),('word/vbaProject.bin','X')])
        self.assert_bad('bad.docx',data,'OFFICE_EMBEDDED_ACTIVE_CONTENT')
    def test_14_reject_missing_office_part(self):
        self.assert_bad('bad.xlsx',zmake([('[Content_Types].xml','<Types/>')]),'OFFICE_PACKAGE_MISSING_PARTS')
    def test_15_bounded_zip_extract_all_formats(self):
        data=zmake([('a/note.txt',b'Note A'),('b/report.docx',docx('Office B')),
                    ('paper.pdf',b'%PDF-1.4\n%%EOF'),('ledger.xlsx',xlsx())])
        docs=formats.expand_upload_zip(data)
        self.assertEqual(len(docs),4)
        self.assertEqual([x[1] for x in docs],['note.txt','report.docx','paper.pdf','ledger.xlsx'])
    def test_16_reject_zip_path_traversal(self):
        with self.assertRaises(formats.FormatError) as e:formats.expand_upload_zip(zmake([('../secret.txt','bad')]))
        self.assertEqual(e.exception.code,'ZIP_UNSAFE_PATH')
    def test_17_reject_zip_backslash(self):
        with self.assertRaises(formats.FormatError) as e:formats.expand_upload_zip(zmake([('a\\evil.txt','bad')]))
        self.assertEqual(e.exception.code,'ZIP_UNSAFE_PATH')
    def test_18_reject_nested_zip(self):
        with self.assertRaises(formats.FormatError) as e:formats.expand_upload_zip(zmake([('inside.zip',zmake([('x.txt','x')]))]))
        self.assertEqual(e.exception.code,'ZIP_NESTING_NOT_SUPPORTED')
    def test_19_reject_duplicate_basename(self):
        with self.assertRaises(formats.FormatError) as e:formats.expand_upload_zip(zmake([('x/a.txt','one'),('y/a.txt','two')]))
        self.assertEqual(e.exception.code,'ZIP_DUPLICATE_BASENAME')
    def test_20_reject_symlink(self):
        buf=io.BytesIO()
        with zipfile.ZipFile(buf,'w') as z:
            info=zipfile.ZipInfo('link.txt');info.create_system=3;info.external_attr=(0o120777)<<16
            z.writestr(info,'target')
        with self.assertRaises(formats.FormatError) as e:formats.expand_upload_zip(buf.getvalue())
        self.assertEqual(e.exception.code,'ZIP_SPECIAL_FILE_REJECTED')
    def test_21_reject_compression_bomb(self):
        with self.assertRaises(formats.FormatError) as e:formats.expand_upload_zip(zmake([('p.txt',b'A'*20000)]))
        self.assertEqual(e.exception.code,'ZIP_COMPRESSION_RATIO_EXCEEDED')
    def test_22_reject_too_many_members(self):
        with patch.object(formats,'MAX_ZIP_ENTRIES',2):
            with self.assertRaises(formats.FormatError) as e:formats.expand_upload_zip(zmake([('a.txt','a'),('b.txt','b'),('c.txt','c')]))
            self.assertEqual(e.exception.code,'ZIP_TOO_MANY_MEMBERS')
    def test_23_reject_member_over_size(self):
        with patch.object(formats,'MAX_DOCUMENT_BYTES',4):
            with self.assertRaises(formats.FormatError) as e:formats.expand_upload_zip(zmake([('a.txt','12345')],zipfile.ZIP_STORED))
            self.assertEqual(e.exception.code,'ZIP_MEMBER_TOO_LARGE')
    def test_24_reject_large_office_xml(self):
        with patch.object(formats,'MAX_PACKAGE_XML_BYTES',30):
            self.assert_bad('contract.docx',docx(),'OFFICE_XML_TOO_LARGE')
    def test_25_empty_zip_rejected(self):
        with self.assertRaises(formats.FormatError) as e:formats.expand_upload_zip(zmake([]))
        self.assertEqual(e.exception.code,'ZIP_NO_DOCUMENTS')


class PersistedFormatTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.path=Path(self.temp.name)/'db.sqlite3'
        self.db=core.connect(self.path);core.initialize(self.db)
        self.bid=bulk.create_batch(self.db,'ACT-02')['batch_id']
    def tearDown(self):
        self.db.close();self.temp.cleanup()
    def drain(self,n=25):
        for _ in range(n):
            x=bulk.process_ingest_once(self.db)
            y=core.process_once(self.db)
            if x=='IDLE' and y=='IDLE':break

    def test_26_binary_docx_end_to_end_preview_acl(self):
        bulk.stage_item(self.db,'ACT-02',self.bid,'word-key','letter.docx',docx('Internal team notes'))
        bulk.seal_batch(self.db,'ACT-02',self.bid);self.drain()
        s=bulk.batch_status(self.db,'ACT-02',self.bid)
        self.assertEqual(s['counts']['processed'],1)
        doc=self.db.execute('SELECT id FROM documents').fetchone()[0]
        self.assertIn('Internal team',core.get_document(self.db,'ACT-02',doc)['preview256'])
        with self.assertRaises(core.AppError):core.get_document(self.db,'ACT-01',doc)
        with self.assertRaises(core.AppError):core.get_document(self.db,'ACT-05',doc)

    def test_27_binary_xlsx_preview(self):
        bulk.stage_item(self.db,'ACT-02',self.bid,'excel-key','ledger.xlsx',xlsx())
        self.drain()
        self.assertEqual(self.db.execute('SELECT status FROM documents').fetchone()[0],'PREVIEW_READY_DEV_ONLY')

    def test_28_pdf_explicitly_not_extracted(self):
        bulk.stage_item(self.db,'ACT-02',self.bid,'pdf-key','notes.pdf',b'%PDF-1.4\n%%EOF')
        bulk.seal_batch(self.db,'ACT-02',self.bid);self.drain()
        s=bulk.batch_status(self.db,'ACT-02',self.bid)
        self.assertEqual(s['counts']['extraction_unavailable'],1)
        self.assertEqual(s['state'],'COMPLETED_WITH_ISSUES')
        doc=self.db.execute('SELECT * FROM documents').fetchone()
        self.assertEqual(core.public_doc(doc)['summary_quality'],'TEXT_EXTRACTION_UNAVAILABLE')

    def test_29_zip_children_atomic(self):
        d=zmake([('sub/a.txt','a'),('sub/b.docx',docx('B text'))],zipfile.ZIP_STORED)
        out=bulk.stage_archive(self.db,'ACT-02',self.bid,'archive-1','upload.zip',d)
        self.assertEqual(out['members'],2);self.assertEqual(out['accepted'],2)
        self.drain()
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM documents').fetchone()[0],2)

    def test_30_zip_replay_and_seal(self):
        data=zmake([('a.txt','Hello archive')],zipfile.ZIP_STORED)
        a=bulk.stage_archive(self.db,'ACT-02',self.bid,'a','archive.zip',data)
        bulk.seal_batch(self.db,'ACT-02',self.bid)
        b=bulk.stage_archive(self.db,'ACT-02',self.bid,'a','archive.zip',data)
        self.assertEqual((a['accepted'],b['accepted']),(1,0))
        self.assertTrue(b['idempotent_replay'])

    def test_31_zip_backpressure_rolls_back_all_children(self):
        data=zmake([('a.txt','a'),('b.txt','b')],zipfile.ZIP_STORED)
        with patch.object(bulk,'MAX_PENDING_ITEMS',1):
            with self.assertRaises(core.AppError) as e:bulk.stage_archive(self.db,'ACT-02',self.bid,'x','test.zip',data)
            self.assertEqual(e.exception.status,429)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM batch_items').fetchone()[0],0)

    def test_32_zip_invalid_member_rolls_back_all(self):
        data=zmake([('a.txt','fine'),('evil.sh','bad')],zipfile.ZIP_STORED)
        with self.assertRaises(core.AppError):bulk.stage_archive(self.db,'ACT-02',self.bid,'x','test.zip',data)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM batch_items').fetchone()[0],0)

    def test_33_zip_foreign_department_denial(self):
        data=zmake([('a.txt','private')],zipfile.ZIP_STORED)
        with self.assertRaises(core.AppError) as e:bulk.stage_archive(self.db,'ACT-05',self.bid,'x','test.zip',data)
        self.assertEqual(e.exception.status,404)

    def test_34_zip_viewer_denial(self):
        data=zmake([('a.txt','private')],zipfile.ZIP_STORED)
        with self.assertRaises(core.AppError) as e:bulk.stage_archive(self.db,'ACT-01',self.bid,'x','test.zip',data)
        self.assertEqual(e.exception.status,403)

    def test_35_zip_replay_persistence(self):
        data=zmake([('a.txt','persist')],zipfile.ZIP_STORED)
        bulk.stage_archive(self.db,'ACT-02',self.bid,'x','test.zip',data)
        self.db.close();self.db=core.connect(self.path)
        self.assertTrue(bulk.stage_archive(self.db,'ACT-02',self.bid,'x','test.zip',data)['idempotent_replay'])
        self.drain()
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM documents').fetchone()[0],1)

    def test_36_zip_child_duplicate_content(self):
        data=zmake([('a.txt','dup content'),('b.txt','dup content')],zipfile.ZIP_STORED)
        bulk.stage_archive(self.db,'ACT-02',self.bid,'x','test.zip',data)
        bulk.seal_batch(self.db,'ACT-02',self.bid);self.drain()
        self.assertEqual(bulk.batch_status(self.db,'ACT-02',self.bid)['counts']['duplicate'],1)

    def test_37_pdf_content_not_disclosed_to_viewer(self):
        bulk.stage_item(self.db,'ACT-02',self.bid,'pdf-1','secret.pdf',b'%PDF-1.4 secret %%EOF')
        self.drain()
        doc=self.db.execute('SELECT id FROM documents').fetchone()[0]
        with self.assertRaises(core.AppError):core.get_document(self.db,'ACT-01',doc)

    def test_39_archive_key_conflict_does_not_change_old_batch(self):
        first=zmake([('a.txt','first')],zipfile.ZIP_STORED)
        other=zmake([('a.txt','changed')],zipfile.ZIP_STORED)
        bulk.stage_archive(self.db,'ACT-02',self.bid,'same-key','test.zip',first)
        with self.assertRaises(core.AppError) as e:bulk.stage_archive(self.db,'ACT-02',self.bid,'same-key','test.zip',other)
        self.assertEqual(e.exception.code,'IDEMPOTENCY_KEY_CONFLICT')
        self.assertEqual(self.db.execute('SELECT count(*) FROM batch_items').fetchone()[0],1)

    def test_40_large_1000_member_archive_progress_and_restart(self):
        raw=zmake([(f'doc{i:04d}.txt',f'Example document {i:04d}') for i in range(1000)],zipfile.ZIP_STORED)
        uploaded=bulk.stage_archive(self.db,'ACT-02',self.bid,'bulk-one','many.zip',raw)
        self.assertEqual(uploaded['members'],1000)
        bulk.seal_batch(self.db,'ACT-02',self.bid)
        self.db.close();self.db=core.connect(self.path)
        for _ in range(1000):
            self.assertEqual(bulk.process_ingest_once(self.db),'IMPORTED')
            self.assertEqual(core.process_once(self.db),'EXTRACTIVE_PREVIEW_READY')
        status=bulk.batch_status(self.db,'ACT-02',self.bid)
        self.assertEqual(status['state'],'COMPLETED')
        self.assertEqual(status['counts']['processed'],1000)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM documents').fetchone()[0],1000)

    def test_38_office_malware_marker_not_real_scan(self):
        blob=docx('EICAR-STANDARD-ANTIVIRUS-TEST-FILE')
        # Marker inside deflate ZIP won't be seen by the synthetic byte scanner;
        # this deliberately illustrates lack of real AV and is not a detection test.
        bulk.stage_item(self.db,'ACT-02',self.bid,'m','marker.docx',blob)
        self.drain()
        self.assertNotEqual(self.db.execute('SELECT status FROM documents').fetchone()[0],'DEV_TEST_QUARANTINED')
        self.assertEqual(core.readiness()['defender_delivery'],'NOT_IMPLEMENTED')

if __name__=='__main__':unittest.main()
