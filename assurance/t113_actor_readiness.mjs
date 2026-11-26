/**
 * T113 design-catalog verification using existing T97, T106, T107 matrices.
 * This is NOT a live SUT, credential, permission or human-approval check.
 */
import {actors as canonicalActors, cases as originalT97} from './actor_tdd/actor_cases.mjs';
import {webSsoCases as originalT106} from './actor_tdd/web_sso_scenarios.mjs';
import {delegationCases as originalT107} from './actor_tdd/api_delegation_scenarios.mjs';

const COUNTS = Object.freeze({T97:378, T106:378, T107:504});
const EXPECTED_ROLES = ['VIEWER', 'REGISTRAR', 'DEPARTMENT_MANAGER'];
const PROFILES = ['PC_CHROMIUM', 'IPHONE_CHROMIUM_EMULATED', 'ANDROID_CHROMIUM_EMULATED'];
const AUTH_CASES = ['OWN_DOCUMENT_USER_DELEGATED','NO_API_BEARER_DENIED','FOREIGN_IDOR_DENIED','REVOKED_ACL_DENIED'];
const WEB_CASES = ['ANONYMOUS_WEB_SIGN_IN','VIEWER_UPLOAD_UI_DENY','FOREIGN_DOCUMENT_IDOR_DENY'];
const LEGACY_CASES = [
  'SELF_SESSION','OWN_CLEAN_CONTENT','FOREIGN_DIRECT_IDOR',
  'SCAN_PENDING_DIRECT','DELETED_RANGE','REVOKED_ACL_DIRECT',
  'FOREIGN_SEARCH_METADATA','SPOOFED_DEPARTMENT_HEADER','ANONYMOUS_CONTENT'
];
function assert(condition, error) { if (!condition) throw new Error(`T113_CATALOG_INVALID: ${error}`); }
function key(actor) { return actor.actorId; }

export function auditActorDesign({actors=canonicalActors,t97=originalT97,t106=originalT106,t107=originalT107} = {}) {
  assert(Array.isArray(actors) && actors.length === 42, '42_ACTORS_REQUIRED');
  assert(Array.isArray(t97) && t97.length === COUNTS.T97, 'T97_COUNT');
  assert(Array.isArray(t106) && t106.length === COUNTS.T106, 'T106_COUNT');
  assert(Array.isArray(t107) && t107.length === COUNTS.T107, 'T107_COUNT');
  const actorIds = new Set(actors.map(key));
  assert(actorIds.size === 42, 'ACTOR_ID_UNIQUE');
  const departments = new Map();
  for (let i=0;i<42;i++) {
    const a = actors[i];
    assert(a.actorId === `ACT-${String(i+1).padStart(2,'0')}`, 'ACTOR_ID_ORDER');
    assert(EXPECTED_ROLES.includes(a.role), 'UNKNOWN_ROLE');
    assert(Number.isInteger(a.departmentId) && a.departmentId >= 1 && a.departmentId <= 14, 'DEPARTMENT_ID');
    assert(typeof a.department === 'string' && a.department.trim().length > 0, 'DEPARTMENT_NAME');
    const row = departments.get(a.departmentId) ?? {name:a.department,roles:new Set()};
    assert(row.name === a.department && !row.roles.has(a.role), 'DUPLICATE_ROLE_OR_DEPARTMENT');
    row.roles.add(a.role); departments.set(a.departmentId,row);
  }
  assert(departments.size === 14, '14_DEPARTMENTS_REQUIRED');
  for (const [dept,row] of departments) {
    assert(EXPECTED_ROLES.every(x=>row.roles.has(x)), `MISSING_DEPARTMENT_ROLE_${dept}`);
  }
  const allCaseIds = new Set();
  function unique(id) {
    assert(typeof id === 'string' && !allCaseIds.has(id), 'DUPLICATE_OR_INVALID_CASE_ID');
    allCaseIds.add(id);
  }
  const count = new Map();
  function add(group,actorId,profile,operation) {
    const k = [group,actorId,profile||'NONE',operation].join('|');
    count.set(k,(count.get(k)||0)+1);
    assert(count.get(k)===1, `DUPLICATE_CASE_${k}`);
  }
  for (const x of t97) {
    unique(x.testId);
    assert(actorIds.has(x.actorId) && LEGACY_CASES.includes(x.caseKey), 'T97_ACTOR_OR_OPERATION');
    assert(x.testId===`T97-${x.actorId}-${x.caseKey}`, 'T97_ID_BINDING');
    assert(x.realSutStatus==='NOT_EXECUTED' && x.approvalStatus==='OPEN_NOT_APPROVED', 'T97_REAL_SUT_FALSE_CLAIM');
    add('T97',x.actorId,null,x.caseKey);
  }
  for (const x of t106) {
    unique(x.id);
    assert(actorIds.has(x.actorId) && PROFILES.includes(x.device) && WEB_CASES.includes(x.operation), 'T106_ACTOR_PROFILE_OPERATION');
    assert(x.id===`T106-${x.actorId}-${x.device}-${x.operation}`, 'T106_ID_BINDING');
    assert(x.realSutStatus==='NOT_EXECUTED' && x.approval==='OPEN_NOT_APPROVED', 'T106_REAL_SUT_FALSE_CLAIM');
    assert(x.precondition==='SIGNED_ST_AND_REAL_SSO_REQUIRED', 'T106_APPROVAL_BYPASS');
    add('T106',x.actorId,x.device,x.operation);
  }
  for (const x of t107) {
    unique(x.id);
    assert(actorIds.has(x.actorId) && PROFILES.includes(x.profile) && AUTH_CASES.includes(x.operation), 'T107_ACTOR_PROFILE_OPERATION');
    assert(x.id===`T107-${x.actorId}-${x.profile}-${x.operation}`, 'T107_ID_BINDING');
    assert(x.realSutStatus==='NOT_EXECUTED' && x.contractStatus==='PROPOSED_NOT_APPROVED', 'T107_REAL_SUT_FALSE_CLAIM');
    assert(Array.isArray(x.requiredEvidence) && x.requiredEvidence.includes('bearer_sub_iss_aud_scp_azp') && x.requiredEvidence.includes('api_authorization_decision'), 'T107_EVIDENCE_REQUIREMENTS');
    const expected = x.operation==='NO_API_BEARER_DENIED' ? '401' : x.operation==='OWN_DOCUMENT_USER_DELEGATED' ? '200_ONLY_IF_CURRENTLY_AUTHORIZED' : '403_OR_404_NO_DATA';
    assert(x.expectedApi===expected, 'T107_EXPECTED_RESPONSE');
    add('T107',x.actorId,x.profile,x.operation);
  }
  for (const a of actors) {
    for (const op of LEGACY_CASES) assert(count.has(`T97|${a.actorId}|NONE|${op}`), 'T97_MISSING_GRID_POINT');
    for (const p of PROFILES) {
      for (const op of WEB_CASES) assert(count.has(`T106|${a.actorId}|${p}|${op}`), 'T106_MISSING_GRID_POINT');
      for (const op of AUTH_CASES) assert(count.has(`T107|${a.actorId}|${p}|${op}`), 'T107_MISSING_GRID_POINT');
    }
  }
  assert(allCaseIds.size===1260, 'TOTAL_CASE_ID_UNIQUENESS');
  return {
    schema:'T113_ACTOR_DESIGN_AUDIT_V1',
    status:'DESIGN_CATALOG_CONSISTENT_OFFLINE',
    source:'existing T97/T106/T107 JavaScript matrices',
    actor_count:42, department_count:14, emulated_profiles:3,
    cases:COUNTS, distinct_design_case_ids:1260,
    required_evidence_for_real_execution:[
      'approved_canonical_REQ072_REQ073_policy',
      'independent_ACT_ID_to_Entra_principal_mapping',
      'T112_product_source_provenance_and_product_implementation',
      'approved_nonproduction_web_api_and_worker_environment',
      'JWT_iss_aud_scp_azp_sub_validation_and_API_acl_log',
      'denied_requests_no_content_or_metadata_leak',
      'redacted_trace_and_signoff_by_accountable_reviewers'
    ],
    real_sut_execution:'NOT_EXECUTED',formal_st_approval:'0/20',release_gate:'NO_GO',
    note:'Design grid assertions are not authorization assertions or physical mobile device tests.'
  };
}
