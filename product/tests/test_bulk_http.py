"""T117 loopback browser/BFF/API/Worker bulk integration; no Azure."""
import http.cookiejar
import json
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor,Request,build_opener,urlopen
from boai import bulk,core
from boai.http_services import create_server

class BulkHttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory()
        cls.db_path=Path(cls.tmp.name)/'store.sqlite3'
        cls.key='local-unit-test-key-not-for-production-00123456789'
        cls.api=create_server('api',cls.db_path,cls.key,0)
        cls.web=create_server('web',cls.db_path,cls.key,0,api_port=cls.api.server_port)
        cls.threads=[threading.Thread(target=s.serve_forever,daemon=True) for s in (cls.api,cls.web)]
        for t in cls.threads:t.start()
        cls.url='http://127.0.0.1:'+str(cls.web.server_port)
    @classmethod
    def tearDownClass(cls):
        for s in (cls.web,cls.api):s.shutdown();s.server_close()
        for t in cls.threads:t.join(timeout=5)
        cls.tmp.cleanup()
    def setUp(self):
        self.browser=build_opener(HTTPCookieProcessor(http.cookiejar.CookieJar()))
    def call(self,path,method='GET',obj=None,csrf=None):
        h={}
        if csrf is not None:h['X-CSRF-Token']=csrf
        body=None
        if obj is not None:
            body=json.dumps(obj).encode();h['Content-Type']='application/json'
        request=Request(self.url+path,data=body,headers=h,method=method)
        try:
            with self.browser.open(request,timeout=5) as r:return r.status,json.loads(r.read())
        except HTTPError as e:return e.code,json.loads(e.read())
    def login(self,actor_id):
        body=urlencode({'actor_id':actor_id}).encode()
        request=Request(self.url+'/dev/login',data=body,headers={'Content-Type':'application/x-www-form-urlencoded'})
        with self.browser.open(request,timeout=5):pass
        status,result=self.call('/session');self.assertEqual(status,200)
        return result['csrf']
    def test_01_end_to_end_batch_upload_and_completion(self):
        csrf=self.login('ACT-02')
        status,b=self.call('/api/v1/batches','POST',{},csrf);self.assertEqual(status,201)
        bid=b['batch_id']
        for i in range(12):
            status,p=self.call(f'/api/v1/batches/{bid}/items','POST',{'client_key':f'e2e-{i}','filename':f'e2e-{i}.txt','content':f'test-BATCH-{bid}-{i}'},csrf)
            self.assertEqual(status,201)
        status,s=self.call(f'/api/v1/batches/{bid}/seal','POST',{},csrf)
        self.assertEqual(status,200);self.assertEqual(s['state'],'PROCESSING')
        db=core.connect(self.db_path)
        try:
            for _ in range(12):
                self.assertEqual(bulk.process_ingest_once(db),'IMPORTED')
                self.assertEqual(core.process_once(db),'EXTRACTIVE_PREVIEW_READY')
        finally:db.close()
        status,s=self.call(f'/api/v1/batches/{bid}')
        self.assertEqual(status,200);self.assertEqual(s['state'],'COMPLETED')
        self.assertEqual(s['counts']['processed'],12)
    def test_02_browser_csrf_required_for_bulk(self):
        self.login('ACT-02')
        status,p=self.call('/api/v1/batches','POST',{})
        self.assertEqual((status,p['error']),(403,'CSRF_DENIED'))
    def test_03_viewer_cannot_create_batch(self):
        csrf=self.login('ACT-01')
        status,p=self.call('/api/v1/batches','POST',{},csrf)
        self.assertEqual((status,p['error']),(403,'ROLE_DENIED'))
    def test_04_foreign_batch_id_is_not_disclosed(self):
        csrf=self.login('ACT-02')
        _,b=self.call('/api/v1/batches','POST',{},csrf)
        self.login('ACT-05')
        status,p=self.call(f'/api/v1/batches/{b["batch_id"]}')
        self.assertEqual((status,p['error']),(404,'NOT_FOUND'))
    def test_05_api_requires_auth(self):
        with self.assertRaises(HTTPError) as x:
            urlopen(f'http://127.0.0.1:{self.api.server_port}/v1/batches',timeout=5)
        self.assertEqual(x.exception.code,401)
    def test_06_duplicate_submission_does_not_create_second_item(self):
        csrf=self.login('ACT-02')
        _,b=self.call('/api/v1/batches','POST',{},csrf);bid=b['batch_id']
        payload={'client_key':'retry-key','filename':'retry.txt','content':'original-retry-content-'+bid}
        _,x=self.call(f'/api/v1/batches/{bid}/items','POST',payload,csrf)
        _,y=self.call(f'/api/v1/batches/{bid}/items','POST',payload,csrf)
        self.assertEqual(x['item_id'],y['item_id'])
        self.assertTrue(y['idempotent_replay'])
    def test_07_browser_page_exposes_multiple_file_input(self):
        with urlopen(self.url+'/') as r:html=r.read().decode('utf-8')
        self.assertIn('id="bulkfiles"',html)
        self.assertIn('multiple',html)
        self.assertIn('id="batchchoice"',html)
    def test_09_list_item_statuses_without_contents(self):
        csrf=self.login('ACT-02')
        _,b=self.call('/api/v1/batches','POST',{},csrf)
        bid=b['batch_id']
        self.call(f'/api/v1/batches/{bid}/items','POST',
                  {'client_key':'unique-http-09','filename':'hello.txt','content':'secret fixture only'},csrf)
        status,p=self.call(f'/api/v1/batches/{bid}/items?offset=0&limit=10')
        self.assertEqual(status,200)
        self.assertEqual(len(p['items']),1)
        self.assertNotIn('content',p['items'][0])

    def test_10_bad_pagination_denied(self):
        csrf=self.login('ACT-02')
        _,b=self.call('/api/v1/batches','POST',{},csrf)
        status,p=self.call(f'/api/v1/batches/{b["batch_id"]}/items?limit=9999')
        self.assertEqual((status,p['error']),(400,'INVALID_PAGINATION'))

    def test_08_manager_can_read_department_progress_not_cross_department(self):
        csrf=self.login('ACT-02')
        _,b=self.call('/api/v1/batches','POST',{},csrf)
        self.login('ACT-03')
        s,p=self.call(f'/api/v1/batches/{b["batch_id"]}')
        self.assertEqual(s,200)
        self.login('ACT-06')
        s,p=self.call(f'/api/v1/batches/{b["batch_id"]}')
        self.assertEqual(s,404)

if __name__=='__main__':unittest.main()
