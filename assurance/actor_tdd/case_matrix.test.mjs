import {test} from 'node:test';
import assert from 'node:assert/strict';
import {actors,cases,departments,roles,operations} from './actor_cases.mjs';
test('42 actors, 14 departments, 3 provisional roles, 9 operations',()=>{
  assert.equal(departments.length,14);assert.equal(roles.length,3);
  assert.equal(actors.length,42);assert.equal(operations.length,9);
  assert.equal(cases.length,378);
  assert.equal(new Set(actors.map(a=>a.actorId)).size,42);
  assert.equal(new Set(cases.map(c=>c.testId)).size,378);
});
test('no product or ST approval inferred from synthetic cases',()=>{
  for(const c of cases){
    assert.equal(c.realSutStatus,'NOT_EXECUTED');
    assert.equal(c.approvalStatus,'OPEN_NOT_APPROVED');
    assert.notEqual(c.ownDeptId,c.foreignDeptId);
  }
});
