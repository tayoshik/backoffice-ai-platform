/**
 * T97 operation-driven E2E skeleton: 42 actors x 9 operations x 3
 * browser profiles. Browser execution is explicitly BLOCKED, not PASS.
 * Mobile profiles are Chromium emulation, not physical iOS/Android.
 */
import {test} from '@playwright/test';
import {cases} from './actor_cases.mjs';
for(const profile of ['pc-chromium','iphone-emulated-chromium','android-emulated-chromium']){
  for(const c of cases){
    test.skip(profile+' '+c.testId,async()=>{
      // No signed authorization, real SSO storage states or approved selectors.
      throw Error('BLOCKED_PENDING_SIGNED_ST_RBAC_AND_NONPROD_SUT');
    });
  }
}
