import { expect, test, type Page } from '@playwright/test'
import type { Application, ApplicationInput, DetectionResult, Plugin, Session } from '../src/features/detection/api'
import { detectionPlugin } from './fixtures/scene-plugins'

async function choose(page: Page, label: string, text: string) {
  const field = page.getByLabel(label, { exact: true }).filter({ visible: true })
  await field.scrollIntoViewIfNeeded()
  await field.locator('.n-base-suffix').click()
  await page.locator('.n-base-select-option:visible').filter({ hasText: text }).click()
  await expect(field).toContainText(text)
}

test('configure image inspection in ordinary plans, start only selected source, retain final evidence and clear it on the next run', async ({ page }) => {
  test.setTimeout(60000)
  const plugin: Plugin = { id: 'label_placement', version: '0.2.0', name: '贴标位置检查', description: '', api_version: 4, config_version: 1, result_version: 1, tasks: ['image'], capabilities: { inputs: ['image'], stateful: false, can_complete: true } }
  let app: Application | undefined, session: Session | undefined
  let evidence: DetectionResult | undefined
  const starts: string[] = []
  const failures: string[] = []
  page.on('pageerror', e => failures.push(e.message))
  let waiting = false
  await page.route('**/api/**', async route => {
    const path = new URL(route.request().url()).pathname, method = route.request().method()
    if (path === '/api/detection/plugins') return route.fulfill({ json: [detectionPlugin, plugin] })
    if (path === '/api/projects') return route.fulfill({ json: { items: [], total: 0 } })
    if (path.startsWith('/api/stations')) {
      const station = { id: 'station', name: '图片工位', online: true, sources: [1, 2].map(i => ({ id: `source-${i}`, name: `图片 ${i}`, kind: 'image', enabled: true })) }
      return route.fulfill({ json: path === '/api/stations' ? { items: [station], total: 1 } : station })
    }
    if (path === '/api/detection/apps' || path === '/api/detection/apps/app') {
      if (method === 'POST' || method === 'PUT') {
        const value: ApplicationInput = route.request().postDataJSON()
        expect(value.plans.every(p => !p.model_id && !p.project_id)).toBe(true)
        app = { id: 'app', name: value.name, revision: 1, created_at: '', updated_at: '', config: { ...value, station_name: '图片工位', plans: value.plans.map(p => ({ ...p, model_name: '', model_sha256: '', project_name: '', source_name: p.source_id, task: 'image', categories: [], plugin_name: plugin.name, plugin_version: plugin.version, plugin_contract: plugin })) } }
        return route.fulfill({ json: app })
      }
      return route.fulfill({ json: { items: app ? [app] : [], total: app ? 1 : 0 } })
    }
    if (path.endsWith('/sessions')) {
      if (method === 'POST') {
        const requested = route.request().postDataJSON().plan_id as string
        starts.push(requested)
        const plan = app!.config.plans.find(p => p.id === requested)!
        const { plans: _plans, ...common } = app!.config
        session = { id: `session-${starts.length}`, app_id: 'app', app_revision: 1, station_id: 'station', source_id: plan.source_id, station_revision: 1, state: waiting ? 'waiting' : 'completed', error: '', processed: waiting ? 0 : 1, expires_at: 0, created_at: '', updated_at: '', context: { ...common, ...plan, plan_id: plan.id, plan_name: plan.name, product_id: '' }, last_result: {} }
        const fail = plan.source_id === 'source-2'
        evidence = { session_id: session.id, station_id: 'station', source_id: plan.source_id, app_revision: 1, station_revision: 1, sequence: 1, width: 960, height: 720, elapsed_ms: 20, evaluated_at: '', detections: [], plugin_result_version: 1,
          scene: { outcome: fail ? 'fail' : 'pass', terminal: true, counts: {}, message: fail ? '贴歪：偏转 31°' : '标签正常', details: { checks: [{ name: '贴标角度', status: fail ? 'fail' : 'pass', message: fail ? '贴歪：偏转 31°' : '角度正常' }] } },
          overlays: [{ label: '标签轮廓', role: fail ? 'issue' : 'target', points: [{ x: .5, y: .5 }, { x: .8, y: .5 }, { x: .8, y: .8 }] }],
          jpeg_base64: 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Y9ZlX8AAAAASUVORK5CYII=',
          judgment: { version: 1, scope: 'final', outcome: fail ? 'fail' : 'pass' } }
        if (!waiting) { session.last_result = { ...evidence, jpeg_base64: undefined }; session.judgment = evidence.judgment }
        return route.fulfill({ json: session })
      }
      return route.fulfill({ json: { items: session ? [session] : [], total: session ? 1 : 0 } })
    }
    if (path.endsWith('/latest')) return route.fulfill({ json: null })
    if (path.endsWith('/evidence')) return route.fulfill({ json: { items: [{ id: 1, sequence: 1, has_image: true }], total: 1 } })
    if (path.endsWith('/evidence/1')) return route.fulfill({ json: { result: evidence } })
    return route.fulfill({ status: 404 })
  })
  await page.goto('/detection')
  await expect(page.getByRole('button', { name: '图片插件演示' })).toHaveCount(0)
  await page.getByRole('button', { name: '创建第一个应用' }).click()
  await page.getByRole('textbox', { name: '应用名称', exact: true }).fill('贴标检测')
  await choose(page, '执行工位', '图片工位')
  for (const i of [1, 2]) {
    if (i === 2) await page.getByRole('button', { name: '添加方案', exact: true }).click()
    await choose(page, '场景插件', '贴标位置检查')
    await expect(page.getByLabel('模型所属项目', { exact: true }).filter({ visible: true })).toHaveCount(0)
    await choose(page, '视频源', `图片 ${i}`)
    await page.getByRole('textbox', { name: '方案名称', exact: true }).filter({ visible: true }).fill(`图片 ${i}`)
    if (i === 2) {
      await page.getByText('检查区域与基准', { exact: true }).filter({ visible: true }).click()
      const left = page.getByRole('textbox', { name: '允许贴标区域左侧位置', exact: true }).filter({ visible: true })
      const height = page.getByRole('textbox', { name: '允许贴标区域高度', exact: true }).filter({ visible: true })
      await expect(left).toHaveValue('56.00')
      await expect(height).toHaveValue('27.50')
      await height.focus()
      await height.press('Tab')
      await expect(height).toHaveValue('27.50')
      await left.fill('56.01')
      await left.press('Tab')
      await height.fill('27.51')
      await height.press('Tab')
    }
  }
  await page.getByRole('button', { name: '保存应用', exact: true }).click()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  expect(app!.config.plans[0]!.plugin_config.allowed).toEqual({ x: .56, y: .5, width: .26, height: .275 })
  expect(app!.config.plans[1]!.plugin_config.allowed).toEqual({ x: .5601, y: .5, width: .26, height: .2751 })
  await page.getByRole('button', { name: '配置', exact: true }).click()
  await page.getByRole('button', { name: '图片 2', exact: true }).click()
  await page.getByText('检查区域与基准', { exact: true }).filter({ visible: true }).click()
  await expect(page.getByRole('textbox', { name: '允许贴标区域左侧位置', exact: true }).filter({ visible: true })).toHaveValue('56.01')
  await expect(page.getByRole('textbox', { name: '允许贴标区域高度', exact: true }).filter({ visible: true })).toHaveValue('27.51')
  await page.getByRole('button', { name: '取消', exact: true }).click()
  await choose(page, '启动方案', '图片 2')
  await page.getByRole('button', { name: '启动检测', exact: true }).click()
  await expect(page.locator('.compact-verdict strong')).toHaveText('NG')
  await expect(page.locator('[data-inspection-overlay]')).toHaveCount(1)
  expect(starts).toEqual([app!.config.plans[1]!.id])
  await expect(page.locator('.label-checks')).toContainText('贴歪：偏转 31°')
  await choose(page, '启动方案', '图片 1')
  waiting = true
  await page.getByRole('button', { name: '启动检测', exact: true }).click()
  await expect(page.locator('[data-inspection-overlay]')).toHaveCount(0)
  await expect(page.locator('.compact-verdict')).toHaveCount(0)
  expect(starts).toEqual(app!.config.plans.slice().reverse().map(p => p.id))
  expect(failures).toEqual([])
})
