"""Loopback-only Web BFF + API HTTP endpoints. No external dependencies."""
from __future__ import annotations

import hmac
import json
import os
import re
import sqlite3
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, unquote, urlsplit
from urllib.request import Request, urlopen

from . import auth, core, bulk

MAX_BODY = 160000
MAX_BINARY_BODY = 8 * 1024 * 1024
DOC_ID = re.compile(r"[0-9a-f]{32}\Z")


def _read_body(handler, limit=MAX_BODY):
    try:
        size = int(handler.headers.get("Content-Length", "0"))
    except ValueError:
        raise core.AppError(400, "INVALID_CONTENT_LENGTH")
    if size < 0 or size > limit:
        raise core.AppError(413, "BODY_TOO_LARGE")
    if handler.headers.get("Transfer-Encoding"):
        raise core.AppError(400, "TRANSFER_ENCODING_NOT_SUPPORTED")
    return handler.rfile.read(size)


def _json(handler, status, body):
    data = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    if status == 429:
        handler.send_header("Retry-After", "5")
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("X-Content-Type-Options", "nosniff")
    handler.send_header("Content-Security-Policy", "default-src 'none'")
    handler.send_header("Content-Length", str(len(data)))
    handler.end_headers()
    handler.wfile.write(data)


def _request_json(handler):
    if handler.headers.get("Content-Type", "").split(";", 1)[0].strip().lower() != "application/json":
        raise core.AppError(415, "JSON_CONTENT_TYPE_REQUIRED")
    try:
        return core.strict_json(_read_body(handler))
    except (ValueError, UnicodeError):
        raise core.AppError(400, "INVALID_JSON") from None


def _client_local(handler):
    return handler.client_address[0] in ("127.0.0.1", "::1")


def _factory_api(db_path, key):
    class ApiHandler(BaseHTTPRequestHandler):
        server_version = "BOAI-LocalAPI/0.1"
        def log_message(self, format, *args):
            # Do not log bearer tokens, document identifiers, query strings or bodies.
            pass

        def do_GET(self): self._dispatch()
        def do_POST(self): self._dispatch()
        def do_DELETE(self): self._dispatch()

        def _dispatch(self):
            db = None
            try:
                if not _client_local(self):
                    raise core.AppError(403, "LOOPBACK_ONLY")
                url = urlsplit(self.path)
                if url.path == "/healthz" and self.command == "GET":
                    return _json(self, 200, core.readiness())
                header = self.headers.get("Authorization", "")
                if not header.startswith("Bearer "):
                    raise core.AppError(401, "BEARER_REQUIRED")
                actor_id = auth.verify(header[7:], key)
                db = core.connect(db_path)
                actor = core.actor_for(db, actor_id)
                # Bulk upload is durable per accepted item; no whole-batch body in memory.
                if self.command == "POST" and url.path == "/v1/batches":
                    payload = _request_json(self)
                    if payload:
                        raise core.AppError(400, "INVALID_BATCH_FIELDS")
                    return _json(self, 201, bulk.create_batch(db,actor_id))
                if self.command == "GET" and url.path == "/v1/batches":
                    return _json(self, 200, {"batches":bulk.list_batches(db,actor_id)})
                if url.path.startswith("/v1/batches/"):
                    parts = url.path.split("/")
                    if len(parts) == 4 and self.command == "GET":
                        return _json(self, 200, bulk.batch_status(db,actor_id,parts[3]))
                    if len(parts) == 5 and self.command == "GET" and parts[4] == "items":
                        params=parse_qs(url.query)
                        if any(k not in ('offset','limit') for k in params) or any(len(v)!=1 for v in params.values()):
                            raise core.AppError(400,'INVALID_PAGINATION')
                        try:
                            offset=int(params.get('offset',['0'])[0])
                            limit=int(params.get('limit',['100'])[0])
                        except ValueError:
                            raise core.AppError(400,'INVALID_PAGINATION') from None
                        return _json(self,200,bulk.list_batch_items(db,actor_id,parts[3],offset=offset,limit=limit))
                    if len(parts) == 5 and self.command == "POST" and parts[4] == "files":
                        if self.headers.get('Content-Type','').split(';',1)[0].strip().lower() != 'application/octet-stream':
                            raise core.AppError(415,'OCTET_STREAM_REQUIRED')
                        params=parse_qs(url.query,keep_blank_values=True)
                        if set(params) != {'filename','client_key'} or any(len(v)!=1 for v in params.values()):
                            raise core.AppError(400,'INVALID_FILE_PARAMETERS')
                        filename=params['filename'][0]
                        client_key=params['client_key'][0]
                        raw=_read_body(self,MAX_BINARY_BODY)
                        if filename.lower().endswith('.zip'):
                            out=bulk.stage_archive(db,actor_id,parts[3],client_key,filename,raw)
                        else:
                            out=bulk.stage_item(db,actor_id,parts[3],client_key,filename,raw)
                        return _json(self,201,out)
                    if len(parts) == 5 and self.command == "POST" and parts[4] == "items":
                        payload = _request_json(self)
                        if set(payload) != {"client_key", "filename", "content"}:
                            raise core.AppError(400, "INVALID_BATCH_ITEM_FIELDS")
                        return _json(self, 201, bulk.stage_item(db,actor_id,parts[3],
                          payload["client_key"],payload["filename"],payload["content"]))
                    if len(parts) == 5 and self.command == "POST" and parts[4] == "seal":
                        payload = _request_json(self)
                        if payload:
                            raise core.AppError(400, "INVALID_BATCH_SEAL_FIELDS")
                        return _json(self, 200, bulk.seal_batch(db,actor_id,parts[3]))
                    raise core.AppError(404,"NOT_FOUND")
                if self.command == "GET" and url.path == "/v1/me":
                    return _json(self, 200, {"actor_id": actor["id"], "department": actor["department"],
                                              "role": actor["role"], "synthetic": True})
                if self.command == "GET" and url.path == "/v1/documents":
                    q = parse_qs(url.query, keep_blank_values=True).get("q", [""])[0]
                    return _json(self, 200, {"documents": core.list_documents(db, actor_id, q)})
                if self.command == "POST" and url.path == "/v1/documents":
                    data = _request_json(self)
                    if set(data) != {"filename", "content"}:
                        raise core.AppError(400, "INVALID_UPLOAD_FIELDS")
                    return _json(self, 201, core.upload(db, actor_id, data["filename"], data["content"]))
                if self.command == "GET" and url.path == "/v1/audit":
                    return _json(self, 200, {"events": core.audit_events(db, actor_id)})
                if url.path.startswith("/v1/documents/"):
                    doc_id = url.path.removeprefix("/v1/documents/")
                    if doc_id.endswith("/acl") and self.command == "POST":
                        doc_id=doc_id[:-4]
                        if not DOC_ID.fullmatch(doc_id):
                            raise core.AppError(404, "NOT_FOUND")
                        data=_request_json(self)
                        if set(data)!={"actor_id","grant"}:
                            raise core.AppError(400, "INVALID_ACL_FIELDS")
                        return _json(self, 200, core.set_document_acl(db,actor_id,doc_id,data["actor_id"],data["grant"]))
                    if not DOC_ID.fullmatch(doc_id):
                        raise core.AppError(404, "NOT_FOUND")
                    if self.command == "GET":
                        return _json(self, 200, core.get_document(db, actor_id, doc_id))
                    if self.command == "DELETE":
                        return _json(self, 200, core.delete_document(db, actor_id, doc_id))
                raise core.AppError(404, "NOT_FOUND")
            except core.AppError as err:
                return _json(self, err.status, {"error": err.code})
            except Exception:
                # Never return SQL errors, auth tokens or secrets to a client.
                return _json(self, 500, {"error": "INTERNAL_ERROR"})
            finally:
                if db is not None:
                    db.close()
    return ApiHandler


HTML = r'''<!doctype html>
<html lang="en"><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>BackOffice AI local development</title>
<style>body{font:16px system-ui;margin:2rem;max-width:56rem;line-height:1.5}input,textarea,select,button{font:inherit;padding:.4em}textarea{width:100%;height:8rem}button{margin:.4em 0}pre{white-space:pre-wrap;border:1px solid #bbb;padding:.8rem}article{border-top:1px solid #bbb;padding:.6rem 0}</style>
<h1>BackOffice AI — local-only prototype</h1>
<p><strong>NOT PRODUCTION:</strong> synthetic accounts, SQLite, synthetic scan, extractive preview only. No Entra, Azure or LLM.</p>
<section id="login"><form method="POST" action="/dev/login"><label>Synthetic actor <select name="actor_id">{{OPTIONS}}</select></label><button type="submit">Use synthetic actor</button></form></section>
<section id="app" hidden><p id="me"></p><form method="POST" action="/dev/logout"><button>Logout</button></form>
<h2>Upload text document</h2><p>Allowed: .txt or .md, max 64 KiB. Worker must be running separately.</p>
<form id="upload"><label>Filename <input id="filename" value="sample.txt" required></label><label>Text <textarea id="content" required></textarea></label><button>Upload</button></form>
<h2>Bulk upload — text, PDF, Word, Excel and ZIP</h2>
<p>Select .txt/.md/.pdf/.docx/.doc/.xlsx/.xls/.zip files (8 MiB maximum per request). ZIP is expanded into bounded individual files. PDF and legacy Office are stored with extraction unavailable; DOCX/XLSX get limited text previews. Synthetic antivirus only; this is NOT a production uploader.</p>
<input id="bulkfiles" type="file" accept=".txt,.md,.pdf,.docx,.doc,.xlsx,.xls,.zip" multiple>
<button id="bulkstart" type="button">Start / resume upload</button>
<select id="batchchoice"><option value="">New batch</option></select>
<button id="bulkrefresh" type="button">Refresh batch progress</button>
<pre id="bulkstatus"></pre>
<h2>Documents in your department</h2><button id="refresh">Refresh</button><div id="docs"></div><h2>Response</h2><pre id="result"></pre></section>
<script>
let csrf="";
async function req(path,opt={}) {const h={...(opt.headers||{})}; if(opt.method && opt.method!=="GET")h["X-CSRF-Token"]=csrf;
if(opt.body && !(opt.body instanceof Blob))h["Content-Type"]="application/json";
const r=await fetch(path,{credentials:"same-origin",...opt,headers:h});const d=await r.json(); if(!r.ok)throw Error(d.error||r.status);return d;}
const result=document.getElementById("result");const docs=document.getElementById("docs");
async function refresh(){try{const r=await req("/api/v1/documents");docs.replaceChildren();for(const x of r.documents){const a=document.createElement("article");
const strong=document.createElement("strong");strong.textContent=x.filename+" — "+x.status; a.append(strong);
const p=document.createElement("p");p.textContent=x.preview256||"Not processed";a.append(p);
const b=document.createElement("button");b.textContent="Delete (manager only)";b.onclick=async()=>{try{result.textContent=JSON.stringify(await req("/api/v1/documents/"+x.id,{method:"DELETE"}));await refresh()}catch(e){result.textContent=e.message}};a.append(b);docs.append(a)}}catch(e){result.textContent=e.message}}
(async()=>{try{const s=await req("/session");csrf=s.csrf;document.getElementById("me").textContent="Signed in as "+s.actor_id+" (synthetic)";document.getElementById("app").hidden=false;document.getElementById("login").hidden=true;await refresh()}catch(e){document.getElementById("login").hidden=false}})();
const bs=document.getElementById("bulkstatus"), choice=document.getElementById("batchchoice");
async function refreshBatches(){try{const x=await req("/api/v1/batches");const current=choice.value;
choice.replaceChildren(new Option("New batch",""));for(const b of x.batches)choice.add(new Option(b.batch_id+" "+b.state,b.batch_id));
if([...choice.options].some(o=>o.value===current))choice.value=current;
bs.textContent=JSON.stringify(x.batches.slice(0,5),null,2);
if(choice.value){const items=await req("/api/v1/batches/"+choice.value+"/items?limit=100");
const failed=items.items.filter(it=>it.state==="FAILED"||it.state==="DUPLICATE");
if(failed.length)bs.textContent+="\nFirst-page warnings: "+JSON.stringify(failed.map(it=>({filename:it.filename,state:it.state,error:it.error_code})),null,2);
}}catch(e){bs.textContent=e.message}}
document.getElementById("bulkrefresh").onclick=refreshBatches;
document.getElementById("bulkstart").onclick=async()=>{const fs=document.getElementById("bulkfiles").files;
if(!fs.length){bs.textContent="Select files first";return}
const btn=document.getElementById("bulkstart");btn.disabled=true;
try{let id=choice.value;if(!id){const b=await req("/api/v1/batches",{method:"POST",body:"{}"});id=b.batch_id;choice.add(new Option(id,id));choice.value=id}
let accepted=0;for(const f of fs){if(!/\.(txt|md|pdf|docx|doc|xlsx|xls|zip)$/i.test(f.name)||f.size>8388608){bs.textContent="Invalid file or over 8 MiB: "+f.name;break}
const bytes=await f.arrayBuffer();const nam=new TextEncoder().encode(f.name+"\u0000");
const concat=new Uint8Array(nam.length+bytes.byteLength);concat.set(nam);concat.set(new Uint8Array(bytes),nam.length);
const h=await crypto.subtle.digest("SHA-256",concat);const key=Array.from(new Uint8Array(h)).map(x=>x.toString(16).padStart(2,"0")).join("");
const address="/api/v1/batches/"+id+"/files?filename="+encodeURIComponent(f.name)+"&client_key="+key;
while(true){try{await req(address,{method:"POST",body:f,headers:{"Content-Type":"application/octet-stream"}});break}
catch(e){if(e.message!=="BACKPRESSURE_RETRY_LATER")throw e;bs.textContent="Backpressure: waiting for Worker to free capacity...";await new Promise(r=>setTimeout(r,5000))}}
accepted++;if(accepted%10===0||accepted===fs.length)bs.textContent="Accepted "+accepted+" / "+fs.length+"; batch "+id;}
if(accepted===fs.length){await req("/api/v1/batches/"+id+"/seal",{method:"POST",body:"{}"});}
await refreshBatches();}catch(e){bs.textContent="Interrupted; re-select files and same batch to resume: "+e.message}
finally{btn.disabled=false}};
document.getElementById("refresh").onclick=refresh;
refreshBatches();
document.getElementById("upload").onsubmit=async(e)=>{e.preventDefault();try{result.textContent=JSON.stringify(await req("/api/v1/documents",{method:"POST",body:JSON.stringify({filename:document.getElementById("filename").value,content:document.getElementById("content").value})}));await refresh()}catch(err){result.textContent=err.message}};
</script></html>'''


def _factory_web(db_path, key, api_port):
    class WebHandler(BaseHTTPRequestHandler):
        server_version = "BOAI-LocalWeb/0.1"
        def log_message(self, format, *args): pass
        def do_GET(self): self._dispatch()
        def do_POST(self): self._dispatch()
        def do_DELETE(self): self._dispatch()

        def _send_cookie(self, status, value, *, clear=False):
            self.send_response(status)
            self.send_header("Location", "/")
            suffix = "Max-Age=0; " if clear else "Max-Age=1800; "
            self.send_header("Set-Cookie", "boai_dev_session=" + value + "; Path=/; HttpOnly; SameSite=Strict; " + suffix)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def _session(self):
            c = SimpleCookie()
            try:
                c.load(self.headers.get("Cookie", ""))
                token = c["boai_dev_session"].value
                actor_id = auth.verify(token, key)
                db = core.connect(db_path)
                try: core.actor_for(db, actor_id)
                finally: db.close()
                return token, actor_id
            except (KeyError, core.AppError):
                raise core.AppError(401, "LOGIN_REQUIRED") from None

        def _same_origin(self):
            origin = self.headers.get("Origin")
            # Origin may be omitted by non-browser clients; CSRF is still mandatory for proxied mutations.
            if origin and origin != "http://" + self.headers.get("Host", ""):
                raise core.AppError(403, "CROSS_ORIGIN_DENIED")

        def _dispatch(self):
            try:
                if not _client_local(self):
                    raise core.AppError(403, "LOOPBACK_ONLY")
                url = urlsplit(self.path)
                if self.command == "GET" and url.path == "/":
                    html = HTML.replace("{{OPTIONS}}", "".join(f'<option value="ACT-{i:02d}">ACT-{i:02d} {core.ROLES[(i-1)%3]} / dept {(i-1)//3+1}</option>' for i in range(1,43)))
                    data=html.encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type","text/html; charset=utf-8")
                    self.send_header("Content-Security-Policy","default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; base-uri 'none'; frame-ancestors 'none'")
                    self.send_header("X-Frame-Options","DENY")
                    self.send_header("X-Content-Type-Options","nosniff")
                    self.send_header("Cache-Control","no-store")
                    self.send_header("Content-Length",str(len(data)))
                    self.end_headers();self.wfile.write(data);return
                if self.command == "POST" and url.path == "/dev/login":
                    self._same_origin()
                    if self.headers.get("Content-Type", "").split(";",1)[0] != "application/x-www-form-urlencoded":
                        raise core.AppError(415,"FORM_REQUIRED")
                    args=parse_qs(_read_body(self).decode("utf-8"))
                    if set(args) != {"actor_id"} or len(args["actor_id"]) != 1:
                        raise core.AppError(400,"INVALID_ACTOR")
                    actor_id=args["actor_id"][0]
                    db=core.connect(db_path)
                    try: core.actor_for(db, actor_id)
                    finally: db.close()
                    return self._send_cookie(303,auth.mint(actor_id,key))
                token, actor_id=self._session()
                if self.command == "POST" and url.path == "/dev/logout":
                    self._same_origin()
                    return self._send_cookie(303,"",clear=True)
                if self.command == "GET" and url.path == "/session":
                    return _json(self,200,{"actor_id":actor_id,"csrf":auth.csrf_for(token,key),"synthetic":True})
                if url.path.startswith("/api/v1/"):
                    if self.command in ("POST","DELETE"):
                        self._same_origin()
                        value=self.headers.get("X-CSRF-Token","")
                        if not hmac.compare_digest(value,auth.csrf_for(token,key)):
                            raise core.AppError(403,"CSRF_DENIED")
                    body=_read_body(self, MAX_BINARY_BODY if url.path.endswith("/files") else MAX_BODY) if self.command=="POST" else None
                    path=url.path.removeprefix("/api")
                    if url.query:path+="?"+url.query
                    request=Request(f"http://127.0.0.1:{api_port}"+path,data=body,method=self.command,
                                    headers={"Authorization":"Bearer "+token,
                                             **({"Content-Type": ("application/octet-stream" if url.path.endswith("/files") else "application/json")} if body is not None else {})})
                    try:
                        with urlopen(request,timeout=5) as rsp:
                            result=rsp.read(MAX_BODY);status=rsp.status
                    except HTTPError as e:
                        result=e.read(MAX_BODY);status=e.code
                    except URLError:
                        raise core.AppError(503,"LOCAL_API_UNAVAILABLE") from None
                    self.send_response(status)
                    self.send_header("Content-Type","application/json; charset=utf-8")
                    self.send_header("Cache-Control","no-store")
                    self.send_header("X-Content-Type-Options","nosniff")
                    self.send_header("Content-Length",str(len(result)))
                    self.end_headers();self.wfile.write(result);return
                raise core.AppError(404,"NOT_FOUND")
            except core.AppError as e:
                return _json(self,e.status,{"error":e.code})
            except (UnicodeError,ValueError):
                return _json(self,400,{"error":"INVALID_REQUEST"})
            except Exception:
                return _json(self,500,{"error":"INTERNAL_ERROR"})
    return WebHandler


def create_server(service, db_path, key, port, *, api_port=8766):
    auth._check_key(key)
    if service not in ("web","api"):
        raise ValueError("unsupported service")
    db=core.connect(db_path)
    try: core.initialize(db)
    finally: db.close()
    handler = _factory_web(db_path,key,api_port) if service=="web" else _factory_api(db_path,key)
    # Deliberately NEVER bind to 0.0.0.0 or publicly exposed interfaces.
    return ThreadingHTTPServer(("127.0.0.1",port),handler)
