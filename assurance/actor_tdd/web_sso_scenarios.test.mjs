import {test} from 'node:test';
import assert from 'node:assert/strict';
import {actors} from './actor_cases.mjs';
import {webSsoCases,devices,entryOperations} from './web_sso_scenarios.mjs';
test('actor/device/operation T106 matrix is complete but unexecuted',()=>{
 assert.equal(actors.length,42);
 assert.equal(devices.length,3);
 assert.equal(entryOperations.length,3);
 assert.equal(webSsoCases.length,378);
 assert.equal(new Set(webSsoCases.map(c=>c.id)).size,378);
 for(const c of webSsoCases){
   assert.equal(c.realSutStatus,'NOT_EXECUTED');
   assert.equal(c.approval,'OPEN_NOT_APPROVED');
   assert.ok(c.expectedApi);
 }
});
