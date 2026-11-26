"""Local loopback HTTP end-to-end tests. NEVER external SUT or actual identities."""
import http.cookiejar
import json
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, Request, build_opener, urlopen

from boai import auth, core
from boai.http_services import create_server

class LocalHttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory()
        cls.db=Path(cls.tmp.name)/"db.sqlite3"
        cls.key="a-long-local-only-secret-key-for-tests-0123456789"
        cls.api=create_server("api",cls.db,cls.key,0)
        cls.web=create_server("web",cls.db,cls.key,0,api_port=cls.api.server_port)
        cls.api_thread=threading.Thread(target=cls.api.serve_forever,daemon=True)
        cls.web_thread=threading.Thread(target=cls.web.serve_forever,daemon=True)
        cls.api_thread.start();cls.web_thread.start()
        cls.root=f"http://127.0.0.1:{cls.web.server_port}"
        cls.api_root=f"http://127.0.0.1:{cls.api.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.web.shutdown();cls.api.shutdown()
        cls.web.server_close();cls.api.server_close()
        cls.web_thread.join(3);cls.api_thread.join(3)
        cls.tmp.cleanup()

    def setUp(self):
        self.opener=build_opener(HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def request(self,path,*,method="GET",obj=None,headers=None,opener=None):
        h=headers.copy() if headers else {}
        body=json.dumps(obj).encode() if obj is not None else None
        if body is not None:h["Content-Type"]="application/json"
        request=Request(self.root+path,body,headers=h,method=method)
        try:
            with (opener or self.opener).open(request,timeout=5) as r:
                return r.status,json.loads(r.read())
        except HTTPError as e:
            return e.code,json.loads(e.read())

    def login(self,actor_id):
        data=urlencode({"actor_id":actor_id}).encode()
        req=Request(self.root+"/dev/login",data,headers={"Content-Type":"application/x-www-form-urlencoded"})
        with self.opener.open(req,timeout=5) as r:self.assertEqual(r.status,200)
        status,s=self.request("/session")
        self.assertEqual(status,200)
        return s["csrf"]

    def test_01_api_anonymous_requires_bearer(self):
        req=Request(self.api_root+"/v1/me")
        with self.assertRaises(HTTPError) as e:urlopen(req,timeout=5)
        self.assertEqual(e.exception.code,401)

    def test_02_web_requires_local_login(self):
        status,p=self.request("/session")
        self.assertEqual((status,p["error"]),(401,"LOGIN_REQUIRED"))

    def test_03_web_synthetic_login_me(self):
        csrf=self.login("ACT-01")
        self.assertTrue(csrf)
        status,p=self.request("/api/v1/me")
        self.assertEqual((status,p["role"]),(200,"VIEWER"))
        self.assertTrue(p["synthetic"])

    def test_04_web_no_csrf_denied(self):
        self.login("ACT-02")
        status,p=self.request("/api/v1/documents",method="POST",obj={"filename":"x.txt","content":"abc"})
        self.assertEqual((status,p["error"]),(403,"CSRF_DENIED"))

    def test_05_browser_csrf_role_and_worker_pipeline(self):
        csrf=self.login("ACT-02")
        status,p=self.request("/api/v1/documents",method="POST",obj={"filename":"http-test.txt","content":"synthetic E2E text"},headers={"X-CSRF-Token":csrf})
        self.assertEqual(status,201)
        doc_id=p["id"]
        db=core.connect(self.db)
        try:self.assertEqual(core.process_once(db),"EXTRACTIVE_PREVIEW_READY")
        finally:db.close()
        status,p=self.request("/api/v1/documents/"+doc_id)
        self.assertEqual(status,200)
        self.assertIn("synthetic E2E",p["preview256"])
        self.assertNotIn("content",p)

    def test_06_viewer_upload_even_with_csrf_denied(self):
        csrf=self.login("ACT-01")
        status,p=self.request("/api/v1/documents",method="POST",obj={"filename":"denied.txt","content":"some data"},headers={"X-CSRF-Token":csrf})
        self.assertEqual((status,p["error"]),(403,"ROLE_DENIED"))

    def test_07_cross_origin_login_denied(self):
        data=urlencode({"actor_id":"ACT-02"}).encode()
        req=Request(self.root+"/dev/login",data,headers={"Content-Type":"application/x-www-form-urlencoded","Origin":"https://evil.invalid"})
        with self.assertRaises(HTTPError) as e:self.opener.open(req,timeout=5)
        self.assertEqual(e.exception.code,403)

    def test_08_wrong_token_rejected_direct_api(self):
        req=Request(self.api_root+"/v1/me",headers={"Authorization":"Bearer bad.bad"})
        with self.assertRaises(HTTPError) as e:urlopen(req,timeout=5)
        self.assertEqual(e.exception.code,401)

    def test_09_local_status_not_production(self):
        with urlopen(self.api_root+"/healthz") as r:data=json.loads(r.read())
        self.assertEqual(data["release"],"NO_GO")
        self.assertEqual(data["status"],"LOCAL_DEVELOPMENT_ONLY")

    def test_10_cross_department_direct_api_denies(self):
        actor="ACT-05"
        csrf=self.login(actor)
        s,p=self.request("/api/v1/documents")
        self.assertEqual(s,200)
        # no new foreign content in dept 2; cross-doc id can be probed via latest known id from dept 1.
        db=core.connect(self.db)
        try:
            row=db.execute("SELECT id FROM documents WHERE department=1 LIMIT 1").fetchone()
        finally:db.close()
        if row:
            s,p=self.request("/api/v1/documents/"+row["id"])
            self.assertEqual((s,p["error"]),(404,"NOT_FOUND"))

if __name__=="__main__":unittest.main()
