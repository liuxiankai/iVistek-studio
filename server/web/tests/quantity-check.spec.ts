import { expect, test, type Page } from '@playwright/test'
import type { ApplicationInput, DetectionResult, Session } from '../src/features/detection/api'
import { detectionPlugin } from './fixtures/scene-plugins'
import { singlePlanApplication, sessionContext, saveApplication } from './fixtures/detection-apps'

const quantityPlugin = {
  ...detectionPlugin,
  id: 'quantity_check',
  name: '目标数量检查',
  version: '1.0.0',
  capabilities: { inputs: ['detections'], stateful: true, can_complete: true },
}
const category = {
  id: 'category',
  name: 'item',
  description: '目标',
  color: '#3678db',
  class_index: 0,
}
const stamp = '2026-11-06T06:00:00Z'
function application() {
  return singlePlanApplication({
    id: 'app',
    project_id: 'project',
    name: '通用数量检查',
    revision: 1,
    created_at: stamp,
    updated_at: stamp,
    config: {
      name: '通用数量检查',
      project_id: 'project',
      station_id: 'station',
      source_id: 'source',
      model_id: 'model',
      plugin_id: 'quantity_check',
      plugin_config: {
        mode: 'continuous',
        rules: [{ category_id: 'category', minimum: 1, maximum: 1 }],
        confirm_frames: 2,
        max_gap_seconds: 2,
        confidence: 0.7,
      },
      confidence: 0.25,
      image_size: 640,
      device: 'auto',
      capture_fps: 3,
      capture_width: 1280,
      duration_seconds: 300,
      project_name: '通用项目',
      station_name: '测试工位',
      source_name: '视频文件',
      model_name: '目标模型',
      model_sha256: 'a'.repeat(64),
      plugin_name: quantityPlugin.name,
      plugin_version: quantityPlugin.version,
      plugin_contract: quantityPlugin,
      task: 'detect',
      categories: [category],
    },
  })
}

async function choose(page: Page, label: string, text: string) {
  const field = page.getByLabel(label, { exact: true }).filter({ visible: true })
  await field.scrollIntoViewIfNeeded()
  await field.locator('.n-base-suffix').click()
  await page.locator('.n-base-select-option:visible').filter({ hasText: text }).click()
  await page.getByRole('dialog').locator('.n-card-header').click()
}

test('quantity configuration validates ranges and preserves a draft when switching scenes', async ({
  page,
}) => {
  let app = application(),
    saved: ApplicationInput | undefined
  const errors: string[] = []
  page.on('pageerror', (e) => errors.push(e.message))
  await page.route('**/api/**', (route) => {
    const path = new URL(route.request().url()).pathname
    if (path === '/api/projects')
      return route.fulfill({ json: { items: [{ id: 'project', name: '通用项目' }], total: 1 } })
    if (path.endsWith('/models'))
      return route.fulfill({ json: { items: [{ id: 'model', name: '目标模型' }], total: 1 } })
    if (path.endsWith('/categories')) return route.fulfill({ json: [category] })
    if (path.endsWith('/plugins')) return route.fulfill({ json: [detectionPlugin, quantityPlugin] })
    if (path === '/api/stations' || path === '/api/stations/station') {
      const station = {
        id: 'station',
        name: '测试工位',
        online: true,
        sources: [{ id: 'source', name: '视频文件', enabled: true }],
      }
      return route.fulfill({
        json: path.endsWith('/station') ? station : { items: [station], total: 1 },
      })
    }
    if (path.endsWith('/sessions')) return route.fulfill({ json: { items: [], total: 0 } })
    if (path === '/api/detection/apps/app' && route.request().method() === 'PUT') {
      saved = route.request().postDataJSON()
      app = saveApplication(app, saved!)
      return route.fulfill({ json: app })
    }
    if (path === '/api/detection/apps') return route.fulfill({ json: { items: [app], total: 1 } })
    return route.fulfill({ status: 404 })
  })
  await page.goto('/detection')
  await page.getByRole('button', { name: '配置', exact: true }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByRole('button', { name: '保存应用' })).toBeEnabled()
  await dialog.getByLabel('数量下限 1', { exact: true }).fill('2')
  await dialog.getByLabel('数量下限 1', { exact: true }).blur()
  await expect(dialog.getByRole('button', { name: '保存应用' })).toBeDisabled()
  await dialog.getByLabel('数量上限 1', { exact: true }).fill('3')
  await dialog.getByLabel('数量上限 1', { exact: true }).blur()
  await choose(page, '判定方式', '确认后结束')
  await choose(page, '场景插件', '通用目标检测')
  await choose(page, '场景插件', '目标数量检查')
  await expect(dialog.getByLabel('数量下限 1', { exact: true })).toHaveValue('2')
  await expect(dialog.getByLabel('判定方式', { exact: true })).toContainText('确认后结束')
  await dialog.getByRole('button', { name: '保存应用' }).click()
  await expect(dialog).toHaveCount(0)
  expect(saved?.plans[0]?.plugin_config).toMatchObject({
    mode: 'until_decision',
    rules: [{ category_id: 'category', minimum: 2, maximum: 3 }],
  })
  expect(errors).toEqual([])
})

test('current judgment changes, expires and becomes history without claiming final success', async ({
  page,
}) => {
  const app = application()
  const record: Session = {
    id: 'session',
    app_id: 'app',
    app_revision: 1,
    station_id: 'station',
    source_id: 'source',
    station_revision: 1,
    state: 'running',
    error: '',
    processed: 2,
    expires_at: 0,
    created_at: stamp,
    updated_at: stamp,
    context: sessionContext(app),
    last_result: {},
    judgment: { version: 1, scope: 'historical', outcome: 'pass' },
  }
  const packet: DetectionResult = {
    session_id: record.id,
    station_id: 'station',
    source_id: 'source',
    app_revision: 1,
    station_revision: 1,
    sequence: 2,
    width: 64,
    height: 64,
    elapsed_ms: 1,
    image_remaining_ms: 8000,
    evaluated_at: stamp,
    plugin_result_version: 1,
    detections: [],
    judgment: { version: 1, scope: 'current', outcome: 'pass' },
    scene: {
      outcome: 'pass',
      terminal: false,
      message: '数量符合要求',
      counts: { category: 1 },
      details: {
        mode: 'continuous',
        confirm_hits: 2,
        confirm_frames: 2,
        checks: [
          {
            category_id: 'category',
            name: '目标',
            minimum: 1,
            maximum: 1,
            count: 1,
            matched: true,
          },
        ],
      },
    },
  }
  let latest: DetectionResult | null = packet
  await page.route('**/api/detection/**', (route) => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith('/apps')) return route.fulfill({ json: { items: [app], total: 1 } })
    if (path.endsWith('/sessions')) return route.fulfill({ json: { items: [record], total: 1 } })
    if (path.endsWith('/latest')) return route.fulfill({ json: latest })
    if (path.endsWith('/stop')) {
      record.state = 'stopped'
      record.last_result = packet
      return route.fulfill({ json: record })
    }
    return route.fulfill({ status: 404 })
  })
  await page.goto('/detection')
  await expect(page.locator('.judgment-summary')).toContainText('当前判定 · 符合要求')
  await expect(page.getByRole('button', { name: '停止检测' })).toBeVisible()
  latest = {
    ...packet,
    judgment: { version: 1, scope: 'current', outcome: 'incomplete' },
    scene: { ...packet.scene, outcome: 'incomplete' },
  }
  await expect(page.locator('.judgment-summary')).toContainText('当前判定 · 待确认')
  latest = {
    ...packet,
    judgment: { version: 1, scope: 'current', outcome: 'fail' },
    scene: { ...packet.scene, outcome: 'fail' },
  }
  await expect(page.locator('.judgment-summary')).toContainText('当前判定 · 不符合要求')
  latest = null
  await expect(page.locator('.judgment-summary')).toContainText('暂无有效判定')
  await expect(page.getByLabel('数量检查结果', { exact: true })).toHaveCount(0)
  await page.getByRole('button', { name: '停止检测' }).click()
  await expect(page.locator('.judgment-summary')).toContainText('历史观测 · 符合要求')
  await expect(page.locator('.judgment-summary')).toContainText('不是最终判定')
  record.state = 'completed'
  record.last_result = { ...packet, scene: { ...packet.scene, terminal: true } }
  record.judgment = { version: 1, scope: 'final', outcome: 'pass' }
  await expect(page.locator('.judgment-summary')).toContainText('最终判定 · 符合要求')
})
