/** T114: Source-derived *design* case registry (not real execution evidence). */
import {createHash} from 'node:crypto';
import {actors, cases as t97} from './actor_tdd/actor_cases.mjs';
import {webSsoCases as t106} from './actor_tdd/web_sso_scenarios.mjs';
import {delegationCases as t107} from './actor_tdd/api_delegation_scenarios.mjs';
import {auditActorDesign} from './t113_actor_readiness.mjs';

export function exportCaseRegistry() {
  // Retain T113's strict full-grid and no-false-PASS assertions.
  const audit = auditActorDesign();
  const entries = [
    ...t97.map(x => ({case_id:x.testId, actor_id:x.actorId, group:'T97',
      profile:'NONE', operation:x.caseKey, expected_http:'DESIGN_ONLY'})),
    ...t106.map(x => ({case_id:x.id, actor_id:x.actorId, group:'T106',
      profile:x.device, operation:x.operation, expected_http:x.expectedApi})),
    ...t107.map(x => ({case_id:x.id, actor_id:x.actorId, group:'T107',
      profile:x.profile, operation:x.operation, expected_http:x.expectedApi}))
  ].sort((a,b) => a.case_id.localeCompare(b.case_id,'en'));
  if(entries.length !== 1260 || new Set(entries.map(x=>x.case_id)).size !== 1260 || actors.length !== 42)
    throw new Error('T114_CATALOG_INTEGRITY_FAILURE');
  // Hash is a reproducible *catalog* fingerprint, NOT an origin signature.
  const json=JSON.stringify(entries);
  return {schema:'T114_ACTOR_CASE_REGISTRY_V1', source:'T97_T106_T107_DESIGN_ONLY',
    audit_schema:audit.schema, actor_count:42, case_count:entries.length,
    entries_sha256:createHash('sha256').update(json).digest('hex'),entries,
    real_sut_execution:'NOT_EXECUTED', release_gate:'NO_GO'};
}
