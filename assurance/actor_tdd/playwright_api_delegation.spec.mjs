/* T107 explicitly skipped until identity and UI contracts are signed. */
import {test,expect} from '@playwright/test';
import {actors} from './actor_cases.mjs';
for(const actor of actors) {
 test.skip('T107 delegated user API + IDOR denial '+actor.actorId,async({page})=>{
   await page.goto(process.env.APPROVED_NONPROD_WEB_URL);
   await page.getByRole('button',{name:'Sign in'}).click();
   await expect(page).toHaveURL(/login\.microsoftonline\.com/);
   await page.goto(process.env.APPROVED_NONPROD_WEB_URL+'/documents/FOREIGN-SYNTHETIC-ID');
   await expect(page.getByText(/Access denied|Not found/)).toBeVisible();
 });
}
