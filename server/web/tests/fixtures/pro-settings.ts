import {expect,type Page} from '@playwright/test'
export async function setStyle(page:Page,mode:string) {
 if(await page.locator('html').evaluate(el=>getComputedStyle(el).colorScheme)===mode)return
 await page.locator('.ant-pro-setting-drawer-handle').click()
 const drawer=page.getByRole('dialog',{name:'布局设置'})
 await drawer.locator('.ant-pro-setting-drawer-block-checkbox-item-'+(mode==='dark'?'realDark':'light')).click()
 await expect(page.locator('html')).toHaveCSS('color-scheme',mode)
 await page.locator('.ant-drawer-mask').click({ position: {x: 5, y: 5} })
 await expect(drawer).toBeHidden()
}
