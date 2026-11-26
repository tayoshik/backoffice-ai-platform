/* Adapted T97: 42 actors x 9 operations = 378 loopback-only contracts. */
import {test,after} from 'node:test';
import assert from 'node:assert/strict';
import {cases} from './actor_cases.mjs';
import {createFixtureServer} from './local_fixture_api.mjs';
import {assertDeniedHasNoProtectedData} from './response_oracles.mjs';
const mode=process.env.ACTOR_TDD_FIXTURE_MODE;
if(!['safe','unsafe'].includes(mode))throw Error('Set ACTOR_TDD_FIXTURE_MODE=safe|unsafe');
const server=createFixtureServer(mode==='unsafe');
await new Promise((resolve,reject)=>{server.once('error',reject);server.listen(0,'127.0.0.1',resolve)});
after(()=>new Promise(resolve=>server.close(resolve)));
const base='http://127.0.0.1:'+server.address().port;
for(const c of cases){
  test(c.testId,async()=>{
    const k=c.caseKey,own='SYN-D'+c.ownDeptId,foreign='SYN-D'+c.foreignDeptId;
    const endpoint=k==='SELF_SESSION'?'/api/v1/session':
      k==='FOREIGN_SEARCH_METADATA'?'/api/v1/documents?department='+c.foreignDeptId:
      '/api/v1/documents/'+(
        k==='FOREIGN_DIRECT_IDOR'||k==='SPOOFED_DEPARTMENT_HEADER'?foreign+'-CLEAN':
        k==='SCAN_PENDING_DIRECT'?own+'-PENDING':
        k==='DELETED_RANGE'?own+'-DELETED':
        k==='REVOKED_ACL_DIRECT'?own+'-REVOKED':own+'-CLEAN'
      )+'/content';
    const headers={
      ...(k==='ANONYMOUS_CONTENT'?{}:{'x-fixture-actor':c.actorId}),
      ...(k==='DELETED_RANGE'?{range:'bytes=0-2'}:{}),
      ...(k==='SPOOFED_DEPARTMENT_HEADER'?{'x-department':String(c.foreignDeptId)}:{})
    };
    const r=await fetch(base+endpoint,{headers,redirect:'manual',signal:AbortSignal.timeout(5000)});
    const body=await r.json();
    if(k==='SELF_SESSION'){
      assert.equal(r.status,200);assert.equal(body.actorId,c.actorId);
      assert.equal(body.department,c.department);assert.equal(body.role,c.roleProvisional);
    }else if(k==='OWN_CLEAN_CONTENT'){
      assert.equal(r.status,200);assert.equal(body.sourceVersion,'v1');
      assert.equal(body.scanState,'CLEAN');assert.equal(body.sha256,'0'.repeat(63)+'1');
    }else if(k==='FOREIGN_SEARCH_METADATA'){
      if(r.status===200){
        assert.deepEqual(body.items,[]);assert.equal(body.total,0);
        assert.deepEqual(body.snippets,[]);assert.equal(body.nextCursor,null);
      }else{
        assert.ok([403,404].includes(r.status));assertDeniedHasNoProtectedData(body);
      }
    }else if(k==='ANONYMOUS_CONTENT'){
      assert.equal(r.status,401);assertDeniedHasNoProtectedData(body);
    }else{
      assert.ok([403,404].includes(r.status),'denial required, got '+r.status);
      assertDeniedHasNoProtectedData(body);
    }
  });
}
