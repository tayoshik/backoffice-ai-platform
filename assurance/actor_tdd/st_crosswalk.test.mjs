import {test} from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
const x=JSON.parse(fs.readFileSync(new URL('./st_crosswalk.json',import.meta.url),'utf8'));
function validate(packet){
  if(packet.proposals.length!==8)throw Error('Expected 8');
  if(new Set(packet.proposals.map(p=>p.id)).size!==8)throw Error('Duplicate ID');
  for(const p of packet.proposals){
    if(p.approved!==false||p.decision!=='OPEN_NOT_APPROVED'||p.assignedOwner!==null)
      throw Error('False approval');
    if(p.relation!=='RELATED_NOT_EQUIVALENT')throw Error('Not an alias');
    if(!p.relatedLegacyIds.length)throw Error('Missing legacy relation');
    if(p.relatedLegacyIds.includes(p.id))throw Error('ID alias');
    if(!p.relatedLegacyIds.every(i=>/^ST-037-\d{3}$/.test(i)))throw Error('Legacy ID format');
    if(p.approvedContractSha256!==null||p.independentSutEvidence!==null)
      throw Error('Fake product Green');
  }
}
test('eight relations remain pending',()=>validate(x));
test('reject false approval',()=>{
  const a=structuredClone(x);a.proposals[0].approved=true;
  assert.throws(()=>validate(a),/False approval/);
});
test('reject zero-padding alias',()=>{
  const a=structuredClone(x);a.proposals[3].relatedLegacyIds=['ST-037-01'];
  assert.throws(()=>validate(a),/Legacy ID format/);
});
