"""T146 regression of patched T118 stdlib XLSX and ZIP path (offline only)."""
import io
import unittest
import zipfile

from boai import formats

NS = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'


def fixture(cell, *, shared='Budget', codec=zipfile.ZIP_STORED):
    z=io.BytesIO()
    ct='http://schemas.openxmlformats.org/package/2006/content-types'
    pkg='http://schemas.openxmlformats.org/package/2006/relationships'
    office='http://schemas.openxmlformats.org/officeDocument/2006/relationships'
    types=(f'<Types xmlns="{ct}"><Override PartName="/xl/workbook.xml" '
           'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/></Types>')
    root=(f'<Relationships xmlns="{pkg}"><Relationship Id="rMain" '
          f'Type="{office}/officeDocument" Target="xl/workbook.xml"/></Relationships>')
    workbook=(f'<workbook xmlns="{NS}" xmlns:r="{office}"><sheets>'
              '<sheet name="Visible" sheetId="1" r:id="rSheet"/></sheets></workbook>')
    rels=(f'<Relationships xmlns="{pkg}"><Relationship Id="rSheet" '
          f'Type="{office}/worksheet" Target="worksheets/sheet1.xml"/></Relationships>')
    sheet=f'<worksheet xmlns="{NS}"><sheetData><row>{cell}</row></sheetData></worksheet>'
    strings=f'<sst xmlns="{NS}"><si><t>{shared}</t></si></sst>'
    with zipfile.ZipFile(z,'w',compression=codec) as out:
        for name,data in [
            ('[Content_Types].xml',types),('_rels/.rels',root),
            ('xl/workbook.xml',workbook),('xl/_rels/workbook.xml.rels',rels),
            ('xl/sharedStrings.xml',strings),('xl/worksheets/sheet1.xml',sheet)
        ]: out.writestr(name,data)
    return z.getvalue()


class RuntimeFormatTests(unittest.TestCase):
    def expect(self, cell,code):
        with self.assertRaises(formats.FormatError) as err:
            formats.extract_preview('fixture.xlsx',fixture(cell))
        expected={'XLSX_SHARED_STRING_INVALID':'OFFICE_STRICT_HOLD_XLSX_SHARED_INDEX',
                  'XLSX_CELL_ERROR':'OFFICE_STRICT_HOLD_XLSX_CELL_ERROR'}
        self.assertEqual(err.exception.code,expected.get(code,code))
    def test_01_negative_shared_index_is_held(self):
        self.expect('<c t="s"><v>-1</v></c>','XLSX_SHARED_STRING_INVALID')
    def test_02_large_shared_index_is_held(self):
        self.expect('<c t="s"><v>999999</v></c>','XLSX_SHARED_STRING_INVALID')
    def test_03_non_number_shared_index_is_held(self):
        self.expect('<c t="s"><v>NaN</v></c>','XLSX_SHARED_STRING_INVALID')
    def test_04_empty_shared_index_is_no_source_text(self):
        self.assertEqual(formats.extract_preview('fixture.xlsx',fixture('<c t="s"><v></v></c>'))[1],'')
    def test_05_formula_cache_is_not_reused(self):
        result=formats.extract_preview('fixture.xlsx',fixture('<c t="str"><f>1+1</f><v>STALE PRIVATE VALUE</v></c>'))
        self.assertNotIn('STALE',result[1])
    def test_06_formula_cache_with_valid_text(self):
        result=formats.extract_preview('fixture.xlsx',fixture(
            '<c t="str"><f>1+1</f><v>BAD</v></c><c t="inlineStr"><is><t>SAFE</t></is></c>'))
        self.assertIn('SAFE',result[1]);self.assertNotIn('BAD',result[1])
    def test_07_excel_error_cell_is_held(self):
        self.expect('<c t="e"><v>#REF!</v></c>','XLSX_CELL_ERROR')
    def test_08_normal_shared_string_regression(self):
        result=formats.extract_preview('fixture.xlsx',fixture('<c t="s"><v>0</v></c>'))
        self.assertIn('Budget',result[1])
    def test_09_inline_text_regression(self):
        result=formats.extract_preview('fixture.xlsx',fixture('<c t="inlineStr"><is><t>Approved</t></is></c>'))
        self.assertIn('Approved',result[1])
    def test_10_bzip2_office_package_denied(self):
        with self.assertRaises(formats.FormatError) as err:
            formats.validate_document('fixture.xlsx',fixture('<c><v>3</v></c>',codec=zipfile.ZIP_BZIP2))
        self.assertEqual(err.exception.code,'ZIP_UNSUPPORTED_COMPRESSION')
    def test_11_unsupported_zip_archive_denied(self):
        out=io.BytesIO()
        with zipfile.ZipFile(out,'w',compression=zipfile.ZIP_BZIP2) as z:
            z.writestr('x.txt','safe')
        with self.assertRaises(formats.FormatError) as err:
            formats.expand_upload_zip(out.getvalue())
        self.assertEqual(err.exception.code,'ZIP_UNSUPPORTED_COMPRESSION')
    def test_12_preview_never_claims_antivirus(self):
        self.assertEqual(formats.extract_preview('fixture.xlsx',fixture('<c><v>1</v></c>'))[2],True)

if __name__=='__main__': unittest.main()
