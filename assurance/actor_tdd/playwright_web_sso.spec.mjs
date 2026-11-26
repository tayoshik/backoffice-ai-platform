/* Actual browser action definitions, never approved for real-SUT execution by this source. */
import {test,expect} from '@playwright/test';
import {actors} from './actor_cases.mjs';
import {devices} from './web_sso_scenarios.mjs';
for (const device of devices) for (const actor of actors) {
 test.skip('T106 '+device+' '+actor.actorId+' web login and foreign-content denial',async({page})=>{
   // Requires approved nonproduction identity/session, configured selectors,
   // trace and storageState, and a signed ST actor binding.
   await page.goto(process.env.SUT_WEB_URL);
   await page.getByRole('link',{name:'Sign in'}).click();
   await expect(page).toHaveURL(/login\.microsoftonline\.com/);
   await page.goto(process.env.SUT_WEB_URL+'/documents/FOREIGN-ID');
   await expect(page.getByText(/Access denied|Not found/)).toBeVisible();
 });
}
