import { expect, test } from '@playwright/test'



test('project list supports retry, empty state and keyboard dialog', async ({ page }) => {
  let available = false
  await page.route('**/api/projects?*', (route) => available
    ? route.fulfill({ json: { items: [], total: 0, page: 1, page_size: 12 } })
    : route.fulfill({ status: 503, json: { message: '服务暂时不可用' } }))
  await page.goto('/')
  await expect(page.getByRole('alert')).toContainText('服务暂时不可用')
  available = true
  await page.getByRole('button', { name: '重试' }).click()
  await expect(page.getByRole('heading', { name: '从第一个项目开始' })).toBeVisible()
  await page.getByRole('button', { name: '创建项目' }).first().click()
  await expect(page.getByRole('textbox', { name: '项目名称' })).toBeFocused()
  await page.keyboard.press('Escape')
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await page.setViewportSize({ width: 1366, height: 768 })
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  await page.screenshot({ path: 'var/verification/project-empty-desktop.png', fullPage: true })
})




