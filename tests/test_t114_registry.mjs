import {test} from 'node:test';
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {exportCaseRegistry} from '../assurance/t114_case_registry.mjs';

test('01 all 1,260 historical design cases re-used without duplication',()=>{
  const x=exportCaseRegistry();
  assert.equal(x.case_count,1260);
  assert.equal(x.actor_count,42);
  assert.equal(new Set(x.entries.map(e=>e.case_id)).size,1260);
});
test('02 exact group counts and actor/case bindings',()=>{
  const x=exportCaseRegistry();
  for (const [g,n] of [['T97',378],['T106',378],['T107',504]])
    assert.equal(x.entries.filter(y=>y.group===g).length,n);
  for (const e of x.entries)assert.ok(e.case_id.startsWith(e.group+'-'+e.actor_id+'-'));
});
test('03 deterministic SHA-256 of canonical case array',()=>{
  const x=exportCaseRegistry();
  assert.equal(createHash('sha256').update(JSON.stringify(x.entries)).digest('hex'),x.entries_sha256);
  assert.equal(exportCaseRegistry().entries_sha256,x.entries_sha256);
});
test('04 no real SUT approval or execution inferred from catalog',()=>{
  const x=exportCaseRegistry();
  assert.equal(x.real_sut_execution,'NOT_EXECUTED');
  assert.equal(x.release_gate,'NO_GO');
});
test('05 T107 denial and conditional allow expectations remain pinned',()=>{
  const x=exportCaseRegistry();
  const y=x.entries.filter(e=>e.group==='T107');
  for(const e of y){
    const exp=e.operation==='NO_API_BEARER_DENIED'?'401':
      e.operation==='OWN_DOCUMENT_USER_DELEGATED'?'200_ONLY_IF_CURRENTLY_AUTHORIZED':'403_OR_404_NO_DATA';
    assert.equal(e.expected_http,exp);
  }
});
