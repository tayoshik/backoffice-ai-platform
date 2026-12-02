"""T118 live loopback Web BFF -> API binary upload protocol checks."""
import http.cookiejar
import json
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode,quote
from urllib.request import HTTPCookieProcessor,Request,build_opener
from boai import bulk,core
from boai.http_services import create_server
from tests.test_t118_formats import docx,xlsx,zmake

class BinaryHttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory()
        cls.db=Path(cls.temp.name)/'db.sqlite3'
        cls.key='fake-demo-local-secret-long-enough-0123456789'
        cls.api=create_server('api',cls.db,cls.key,0)
        cls.web=create_server('web',cls.db,cls.key,0,api_port=cls.api.server_port)
        cls.threads=[threading.Thread(target=x.serve_forever,daemon=True) for x in (cls.api,cls.web)]
        for t in cls.threads:t.start()
        cls.url='http://127.0.0.1:'+str(cls.web.server_port)
    @classmethod
    def tearDownClass(cls):
        for x in (cls.web,cls.api):x.shutdown();x.server_close()
        for t in cls.threads:t.join(timeout=5)
        cls.temp.cleanup()
    def setUp(self):
        self.client=build_opener(HTTPCookieProcessor(http.cookiejar.CookieJar()))
        request=Request(self.url+'/dev/login',data=urlencode({'actor_id':'ACT-02'}).encode(),
                        headers={'Content-Type':'application/x-www-form-urlencoded'})
        self.client.open(request).close()
        code,data=self.call('/session');self.assertEqual(code,200)
        self.csrf=data['csrf']
        code,data=self.call('/api/v1/batches',verb='POST',json_body={})
        self.assertEqual(code,201)
        self.bid=data['batch_id']
    def call(self,path,verb='GET',json_body=None,raw=None,csrf=True):
        headers={}
        if csrf and verb != 'GET':headers['X-CSRF-Token']=self.csrf
        data=None
        if json_body is not None:
            data=json.dumps(json_body).encode();headers['Content-Type']='application/json'
        if raw is not None:
            data=raw;headers['Content-Type']='application/octet-stream'
        req=Request(self.url+path,data=data,headers=headers,method=verb)
        try:
            with self.client.open(req,timeout=6) as res:return res.status,json.loads(res.read())
        except HTTPError as err:return err.code,json.loads(err.read())
    def upload(self,name,raw,key='test-file-key',csrf=True):
        path=f'/api/v1/batches/{self.bid}/files?filename={quote(name)}&client_key={key}'
        return self.call(path,'POST',raw=raw,csrf=csrf)
    def test_01_docx_web_to_api_worker(self):
        st,res=self.upload('contract.docx',docx('Approved personnel'))
        self.assertEqual(st,201)
        db=core.connect(self.db)
        try:
            bulk.process_ingest_once(db);core.process_once(db)
            s=bulk.batch_status(db,'ACT-02',self.bid)
            self.assertEqual(s['counts']['processed'],1)
        finally:db.close()
    def test_02_excel_api(self):
        st,res=self.upload('budget.xlsx',xlsx())
        self.assertEqual(st,201)
    def test_03_pdf_api_archive_only(self):
        st,res=self.upload('report.pdf',b'%PDF-1.4\n%%EOF')
        self.assertEqual(st,201)
        db=core.connect(self.db)
        try:
            for _ in range(20):
                bulk.process_ingest_once(db);core.process_once(db)
                if bulk.batch_status(db,'ACT-02',self.bid)['counts']['extraction_unavailable']==1:break
            self.assertEqual(bulk.batch_status(db,'ACT-02',self.bid)['counts']['extraction_unavailable'],1)
        finally:db.close()
    def test_04_zip_http_multi(self):
        st,res=self.upload('all.zip',zmake([('a.txt','a123'),('b.txt','b123')]))
        self.assertEqual(st,201);self.assertEqual(res['members'],2)
        st,again=self.upload('all.zip',zmake([('a.txt','a123'),('b.txt','b123')]))
        self.assertEqual(st,201);self.assertTrue(again['idempotent_replay'])
    def test_05_zip_unsafe_denied(self):
        st,res=self.upload('bad.zip',zmake([('../bad.txt','bad')]))
        self.assertEqual((st,res['error']),(400,'ZIP_UNSAFE_PATH'))
    def test_06_binary_csrf_denied(self):
        st,res=self.upload('sample.pdf',b'%PDF-1.4\n%%EOF',csrf=False)
        self.assertEqual((st,res['error']),(403,'CSRF_DENIED'))
    def test_07_bin_size_limit(self):
        from boai.http_services import _read_body, MAX_BINARY_BODY
        import io
        class Fake:
            headers={'Content-Length':str(MAX_BINARY_BODY+1)}
            rfile=io.BytesIO()
        with self.assertRaises(core.AppError) as e:_read_body(Fake(),MAX_BINARY_BODY)
        self.assertEqual((e.exception.status,e.exception.code),(413,'BODY_TOO_LARGE'))
    def test_08_ui_exposes_formats(self):
        with self.client.open(self.url+'/') as r:html=r.read().decode()
        for ext in ('.pdf','.docx','.xlsx','.zip','.doc','.xls'):
            self.assertIn(ext,html)

if __name__=='__main__':unittest.main()
