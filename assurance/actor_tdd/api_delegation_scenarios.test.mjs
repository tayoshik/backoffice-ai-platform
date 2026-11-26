import {test} from 'node:test';
import assert from 'node:assert/strict';
import {actors} from './actor_cases.mjs';
import {delegationCases,profiles,operations} from './api_delegation_scenarios.mjs';
test('T107 actor x device x delegated operation design only',()=>{
 assert.equal(actors.length,42);
 assert.equal(profiles.length,3);
 assert.equal(operations.length,4);
 assert.equal(delegationCases.length,504);
 assert.equal(new Set(delegationCases.map(x=>x.id)).size,504);
 for(const x of delegationCases) {
   assert.equal(x.realSutStatus,'NOT_EXECUTED');
   assert.equal(x.contractStatus,'PROPOSED_NOT_APPROVED');
   assert.ok(x.requiredEvidence.includes('bearer_sub_iss_aud_scp_azp'));
 }
});
