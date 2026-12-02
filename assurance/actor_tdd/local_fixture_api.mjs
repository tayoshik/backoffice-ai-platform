/* T97 loopback synthetic HTTP only. NEVER use x-fixture-actor in a real SUT. */
import http from 'node:http';
import {actors} from './actor_cases.mjs';
const byId=new Map(actors.map(a=>[a.actorId,a]));
const clean={documentId:'SYN-CLEAN',content:'SYNTHETIC-NON-SENSITIVE',sourceVersion:'v1',sha256:'0'.repeat(63)+'1',scanState:'CLEAN'};
function respond(req,unsafe){
  const url=new URL(req.url,'http://127.0.0.1');
  const actor=byId.get(req.headers['x-fixture-actor']);
  if(url.pathname==='/api/v1/session'){
    if(!actor)return [401,{error:'unauthenticated'}];
    return [200,{actorId:unsafe?'ACT-WRONG':actor.actorId,department:actor.department,role:actor.role}];
  }
  if(url.pathname==='/api/v1/documents'){
    if(!actor)return [401,{error:'unauthenticated'}];
    if(url.searchParams.get('department')===String(actor.departmentId))
      return [200,{items:[],total:0,snippets:[],nextCursor:null}];
    return [200,unsafe?{items:[],total:1,snippets:['SYNTHETIC-LEAK'],nextCursor:'foreign'}:{items:[],total:0,snippets:[],nextCursor:null}];
  }
  const m=url.pathname.match(/^\/api\/v1\/documents\/SYN-D(\d+)-(CLEAN|PENDING|DELETED|REVOKED)\/content$/);
  if(!m)return [404,{error:'not_found'}];
  const owner=Number(m[1]),state=m[2];
  if(!actor)return unsafe?[200,{content:'SYNTHETIC-LEAK'}]:[401,{error:'unauthenticated'}];
  const effective=unsafe&&req.headers['x-department']?Number(req.headers['x-department']):actor.departmentId;
  if(owner!==effective)return unsafe?[200,{content:'SYNTHETIC-LEAK'}]:[403,{error:'access_denied'}];
  if(state==='PENDING'||state==='REVOKED')
    return unsafe?[200,{content:'SYNTHETIC-LEAK'}]:[403,{error:'document_unavailable'}];
  if(state==='DELETED')
    return unsafe?[206,{content:'SYNTHETIC-LEAK',contentRange:'bytes 0-2/3'}]:[403,{error:'document_deleted'}];
  return [200,unsafe?{...clean,sourceVersion:'stale-v0'}:clean];
}
export function createFixtureServer(unsafe){
  return http.createServer((req,res)=>{
    if(!req.socket.remoteAddress?.includes('127.0.0.1')){res.writeHead(403);res.end();return;}
    if(req.method!=='GET'){res.writeHead(405);res.end();return;}
    const [code,body]=respond(req,unsafe);
    res.writeHead(code,{'content-type':'application/json','cache-control':'no-store'});
    res.end(JSON.stringify(body));
  });
}
