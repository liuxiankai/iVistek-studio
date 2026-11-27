import { expect, test } from '@playwright/test'

test.beforeEach(async ({ page }) => {
  if (!process.env.IVISTEK_LIVE) await page.route('**/api/system/ai', route => route.fulfill({ json: {revision:0,enabled:false,base_url:'',model:'',daily_requests:100,max_output_tokens:4096,has_key:false} }))
  if (!process.env.IVISTEK_LIVE) await page.route('**/api/detection/plugins/status', (route) => route.fulfill({ json: [] }))
})

test('plugin diagnostics isolate failed plugins and clear stale status on refresh failure', async ({ page }) => {
  await page.route('**/api/system', (route) => route.fulfill({ json: { services: ['platform', 'trainer', 'inference'].map((role) => ({ role, service_id: role, state: 'online', capabilities: [] })) } }))
  let available = true
  await page.route('**/api/detection/plugins/status', (route) => available
    ? route.fulfill({ json: [{ id: 'example', name: '通用测试场景', version: '1.0.0', available: true, error: '' }, { id: 'broken', available: false, error: '插件加载失败或接口不兼容' }] })
    : route.fulfill({ status: 503, body: '{}' }))
  await page.goto('/system')
  const plugins = page.getByRole('region', { name: '场景插件' })
  await expect(plugins.getByText('已加载', { exact: true })).toBeVisible()
  await expect(plugins.getByText('不可用', { exact: true })).toBeVisible()
  await expect(page.getByText('3 / 3 已连接')).toBeVisible()
  available = false
  await plugins.getByRole('button', { name: '刷新插件' }).click()
  await expect(plugins.getByRole('status')).toContainText('无法读取插件状态')
  await expect(plugins.getByText('已加载', { exact: true })).toHaveCount(0)
})

test('server lists three processes and clears stale connectivity on outage', async ({ page }) => {
  let available = true
  await page.route('**/api/system', (route) => available
    ? route.fulfill({ json: { services: ['platform', 'trainer', 'inference'].map((role) => ({ role, service_id: role, state: 'online', capabilities: ['health.v1'] })) } })
    : route.fulfill({ status: 503, body: '{}' }))
  await page.goto('/system')
  await expect(page.getByText('3 / 3 已连接', { exact: true })).toBeVisible()
  await expect(page.getByRole('article', { name: '工位连接' })).toHaveCount(0)
  available = false
  await page.getByRole('button', { name: '刷新状态' }).click()
  await expect(page.getByRole('alert')).toBeVisible()
  await expect(page.getByText('0 / 3 已连接', { exact: true })).toBeVisible()
  available = true
  await page.getByRole('button', { name: '刷新状态' }).click()
  await expect(page.getByRole('alert')).toHaveCount(0)
  await expect(page.getByText('3 / 3 已连接', { exact: true })).toBeVisible()
  await page.setViewportSize({ width: 1366, height: 768 })
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
})

test('malformed or duplicate service list does not show readiness', async ({ page }) => {
  await page.route('**/api/system', (route) => route.fulfill({ json: { services: ['platform', 'platform', 'inference'].map((role) => ({ role, service_id: role, state: 'online', capabilities: [] })) } }))
  await page.goto('/system')
  await expect(page.getByRole('alert')).toContainText('格式不匹配')
  await expect(page.getByRole('article')).toHaveCount(0)
})

test('live server services are visible', async ({ page }) => {
  test.skip(!process.env.IVISTEK_LIVE, 'Start shared/tools/dev.py first')
  const errors: string[] = []
  page.on('pageerror', (error) => errors.push(error.message))
  await page.goto('/system')
  await expect(page.getByText('3 / 3 已连接', { exact: true })).toBeVisible()
  await expect(page.getByRole('article', { name: '工位连接' })).toHaveCount(0)
  await page.screenshot({ path: 'var/verification/workspace.png', fullPage: true })
  expect(errors).toEqual([])
})
