/** T106 Step1 only: actor x profile x Web entry operation definitions, no browser run. */
import {actors} from './actor_cases.mjs';
export const devices=['PC_CHROMIUM','IPHONE_CHROMIUM_EMULATED','ANDROID_CHROMIUM_EMULATED'];
export const entryOperations=['ANONYMOUS_WEB_SIGN_IN','VIEWER_UPLOAD_UI_DENY','FOREIGN_DOCUMENT_IDOR_DENY'];
export const webSsoCases=actors.flatMap(actor=>devices.flatMap(device=>entryOperations.map(operation=>({
  id:'T106-'+actor.actorId+'-'+device+'-'+operation,
  actorId:actor.actorId,department:actor.department,role:actor.role,
  device,operation,precondition:'SIGNED_ST_AND_REAL_SSO_REQUIRED',
  expectedApi:operation==='ANONYMOUS_WEB_SIGN_IN'?'302_LOGIN_REDIRECT':
    operation==='VIEWER_UPLOAD_UI_DENY'&&actor.role==='VIEWER'?'403_ON_DIRECT_POST':
    operation==='FOREIGN_DOCUMENT_IDOR_DENY'?'403_OR_404':'RBAC_REVIEW_REQUIRED',
  realSutStatus:'NOT_EXECUTED',approval:'OPEN_NOT_APPROVED'
}))));
