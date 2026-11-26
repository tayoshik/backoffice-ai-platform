import {test} from 'node:test';
import assert from 'node:assert/strict';
import {actors,cases as t97} from '../assurance/actor_tdd/actor_cases.mjs';
import {webSsoCases as t106} from '../assurance/actor_tdd/web_sso_scenarios.mjs';
import {delegationCases as t107} from '../assurance/actor_tdd/api_delegation_scenarios.mjs';
import {auditActorDesign} from '../assurance/t113_actor_readiness.mjs';

function fixtures(){return {actors:structuredClone(actors),t97:structuredClone(t97),t106:structuredClone(t106),t107:structuredClone(t107)};}
function rejected(change) {
  const copy=fixtures();change(copy);
  assert.throws(()=>auditActorDesign(copy),/T113_CATALOG_INVALID/);
}
test('01 exact original T97/T106/T107 grid is coherent, not real-SUT Green',()=>{
  const result=auditActorDesign();
  assert.equal(result.distinct_design_case_ids,1260);
  assert.deepEqual(result.cases,{T97:378,T106:378,T107:504});
  assert.equal(result.real_sut_execution,'NOT_EXECUTED');
  assert.equal(result.release_gate,'NO_GO');
});
test('02 missing one actor rejects',()=>rejected(x=>{x.actors.pop();}));
test('03 unexpected actor role rejects',()=>rejected(x=>{x.actors[0].role='ADMIN';}));
test('04 missing T97 scenario rejects',()=>rejected(x=>{x.t97.pop();}));
test('05 duplicated T106 scenario rejects',()=>rejected(x=>{x.t106[0]=structuredClone(x.t106[1]);}));
test('06 foreign IDOR changed to 200 rejects',()=>rejected(x=>{
  x.t107.find(z=>z.operation==='FOREIGN_IDOR_DENIED').expectedApi='200';
}));
test('07 unexecuted status overwritten with PASS rejects',()=>rejected(x=>{x.t97[0].realSutStatus='PASS';}));
test('08 unapproved T106 case changed to approved rejects',()=>rejected(x=>{x.t106[0].approval='APPROVED';}));
test('09 missing API authorization decision evidence rejects',()=>rejected(x=>{
  x.t107[0].requiredEvidence=['bearer_sub_iss_aud_scp_azp'];
}));
test('10 fake T107 device profile rejects',()=>rejected(x=>{x.t107[0].profile='PHYSICAL_IPHONE';}));
test('11 T106 approval precondition removed rejects',()=>rejected(x=>{x.t106[0].precondition='NONE';}));
test('12 overlapping T97 test IDs reject',()=>rejected(x=>{x.t97[1].testId=x.t97[0].testId;}));
