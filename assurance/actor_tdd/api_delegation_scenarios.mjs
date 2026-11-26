/** T107 design-only user-delegation matrix, 42 actors x 3 profiles x 4 operations. */
import {actors} from './actor_cases.mjs';
export const profiles=['PC_CHROMIUM','IPHONE_CHROMIUM_EMULATED','ANDROID_CHROMIUM_EMULATED'];
export const operations=['OWN_DOCUMENT_USER_DELEGATED','NO_API_BEARER_DENIED','FOREIGN_IDOR_DENIED','REVOKED_ACL_DENIED'];
export const delegationCases=actors.flatMap(actor=>profiles.flatMap(profile=>operations.map(op=>({
 id:'T107-'+actor.actorId+'-'+profile+'-'+op,
 actorId:actor.actorId,department:actor.department,roleProvisional:actor.role,
 profile,operation:op,
 userSteps:op==='OWN_DOCUMENT_USER_DELEGATED'?
  'Sign in via Entra; choose own approved document; load via user-bound API bearer token':
  op==='NO_API_BEARER_DENIED'?
  'Sign in Web; send direct API GET without Authorization bearer; confirm 401':
  op==='FOREIGN_IDOR_DENIED'?
  'Sign in; paste a document identifier owned by another department; confirm 403 or 404':
  'Revoke document ACL; retry an old Web link and previously obtained cursor; confirm no leak',
 expectedApi:op==='NO_API_BEARER_DENIED'?'401':
  op==='OWN_DOCUMENT_USER_DELEGATED'?'200_ONLY_IF_CURRENTLY_AUTHORIZED':'403_OR_404_NO_DATA',
 requiredEvidence:['web_session_subject','bearer_sub_iss_aud_scp_azp','api_authorization_decision','observer_side_effect_count'],
 contractStatus:'PROPOSED_NOT_APPROVED',realSutStatus:'NOT_EXECUTED'
}))));
