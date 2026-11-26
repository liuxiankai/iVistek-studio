import { test, expect } from '@playwright/test'
import type { DetectionResult, Session } from '../src/features/detection/api'
import { detectionPlugin } from './fixtures/scene-plugins'
import { singlePlanApplication, sessionContext } from './fixtures/detection-apps'

const id = 'a'.repeat(32),
  stamp = '2026-11-06T06:00:00.000000+00:00'
const app = singlePlanApplication({
  id: 'b'.repeat(32),
  project_id: 'project',
  name: '外观检查',
  revision: 1,
  created_at: stamp,
  updated_at: stamp,
  config: {
    name: '外观检查',
    project_id: 'project',
    station_id: 'station',
    source_id: 'camera',
    model_id: 'model',
    plugin_id: 'object_detection',
    plugin_config: {},
    confidence: 0.25,
    image_size: 640,
    device: 'auto',
    capture_fps: 3,
    capture_width: 1280,
    duration_seconds: 300,
    project_name: '通用项目',
    station_name: '一号工位',
    source_name: '摄像头',
    model_name: '目标模型',
    model_sha256: 'a'.repeat(64),
    plugin_name: detectionPlugin.name,
    plugin_version: detectionPlugin.version,
    plugin_contract: detectionPlugin,
    task: 'detect',
    categories: [
      { id: 'part', name: 'part', description: '零件', color: '#3678db', class_index: 0 },
    ],
  },
})
const summary = {
  id,
  app_id: app.id,
  app_name: app.name,
  station_id: 'station',
  station_name: '一号工位',
  product_id: 'SN001',
  plan_name: '外观方案',
  state: 'stopped',
  end_reason: 'stopped',
  created_at: stamp,
  ended_at: stamp,
  processed: 8,
  evidence_saved: 3,
  judgment: { version: 1, scope: 'historical', outcome: 'pass' },
}
const session: Session = {
  id,
  app_id: app.id,
  app_revision: 1,
  station_id: 'station',
  source_id: 'camera',
  station_revision: 1,
  state: 'stopped',
  error: '上位机已停止检测',
  processed: 8,
  expires_at: 0,
  created_at: stamp,
  updated_at: stamp,
  ended_at: stamp,
  request_id: 'request-1',
  context: { ...sessionContext(app), product_id: 'SN001' },
  last_result: {},
  judgment: { version: 1, scope: 'historical', outcome: 'pass' },
}
const jpeg =
  '/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAP//////////////////////////////////////////////////////////////////////////////////////2wBDAf//////////////////////////////////////////////////////////////////////////////////////wAARCAABAAEDASIAAhEBAxEB/8QAFQABAQAAAAAAAAAAAAAAAAAAAAf/xAAUEAEAAAAAAAAAAAAAAAAAAAAA/8QAFAEBAAAAAAAAAAAAAAAAAAAAAD/8QAFBEBAAAAAAAAAAAAAAAAAAAAAP/EABQRAQAAAAAAAAAAAAAAAAAAAAD/2gAMAwEAAhEDEQA/AH8Af//Z'
const result: DetectionResult = {
  session_id: id,
  station_id: 'station',
  source_id: 'camera',
  app_revision: 1,
  station_revision: 1,
  plugin_result_version: 1,
  sequence: 8,
  width: 1,
  height: 1,
  elapsed_ms: 2,
  evaluated_at: stamp,
  jpeg_base64: jpeg,
  detections: [],
  judgment: { version: 1, scope: 'historical', outcome: 'pass' },
  scene: { outcome: 'pass', terminal: false, message: '历史观测', counts: { part: 2 } },
}

test('record search retries, paginates, filters and never labels stopped success as final', async ({
  page,
}) => {
  let fail = true
  const queries: URLSearchParams[] = []
  await page.route('**/api/detection/records?**', (route) => {
    const query = new URL(route.request().url()).searchParams
    queries.push(query)
    return fail
      ? route.fulfill({ status: 503, json: { message: '记录服务暂时不可用' } })
      : route.fulfill({
          json: { items: [summary], total: 21, page: Number(query.get('page')), page_size: 20 },
        })
  })
  await page.goto('/detection-records')
  await expect(page.getByText('记录服务暂时不可用')).toBeVisible()
  fail = false
  await page.getByRole('button', { name: '重试', exact: true }).click()
  await expect(page.locator('tbody')).toContainText('SN001')
  await expect(page.locator('tbody')).toContainText('未完成判定')
  await expect(page.locator('tbody')).toContainText('历史观测 · 符合要求')
  await page.getByRole('button', { name: '下一页' }).click()
  await expect.poll(() => queries.at(-1)?.get('page')).toBe('2')
  await page.getByLabel('查询产品编号', { exact: true }).fill('SN001')
  await page.getByLabel('查询工位', { exact: true }).fill('一号')
  await page.getByLabel('查询方案', { exact: true }).fill('外观')
  await page.getByRole('button', { name: '查询', exact: true }).click()
  await expect.poll(() => queries.at(-1)?.get('product_id')).toBe('SN001')
  expect(queries.at(-1)?.get('station')).toBe('一号')
  expect(queries.at(-1)?.get('plan')).toBe('外观')
  expect(queries.at(-1)?.get('page')).toBe('1')
  await page.screenshot({ path: 'var/verification/detection-records.png', fullPage: true })
})

test('historical evidence renders paired image, reports pruning and clears missing frames', async ({
  page,
}) => {
  let missing = false
  await page.route('**/api/detection/**', (route) => {
    const url = new URL(route.request().url()),
      path = url.pathname
    if (path.endsWith('/records'))
      return route.fulfill({ json: { items: [summary], total: 1, page: 1, page_size: 20 } })
    if (path.endsWith(`/sessions/${id}`)) return route.fulfill({ json: session })
    if (path.endsWith('/evidence'))
      return route.fulfill({
        json: {
          items: [
            {
              id: 2,
              sequence: 8,
              reason: 'judgment',
              outcome: 'pass',
              message: '观测变化',
              created_at: stamp,
              has_image: true,
            },
            {
              id: 1,
              sequence: 1,
              reason: 'first',
              outcome: 'observed',
              message: '首次',
              created_at: stamp,
              has_image: true,
            },
          ],
          total: 2,
          saved: 3,
          page: 1,
          page_size: 20,
        },
      })
    if (path.endsWith('/evidence/2')) return route.fulfill({ json: { id: 2, result } })
    if (path.endsWith('/evidence/1'))
      return missing
        ? route.fulfill({ status: 404, json: { message: '该关键记录已按保存策略清理' } })
        : route.fulfill({ json: { id: 1, result: { ...result, sequence: 1 } } })
    return route.fulfill({ status: 404 })
  })
  await page.goto(`/detection-records?session=${id}`)
  const dialog = page.getByRole('dialog', { name: '检测记录详情' })
  await expect(dialog).toContainText('部分关键记录已按保存策略清理')
  await expect(dialog.getByRole('img', { name: '历史检测关键画面' })).toBeVisible()
  await expect(dialog.getByLabel('历史类别数量')).toContainText('零件：2')
  await expect(dialog).not.toContainText('最终判定 · 符合要求')
  await dialog.getByRole('img', { name: '历史检测关键画面' }).scrollIntoViewIfNeeded()
  await page.screenshot({ path: 'var/verification/detection-record-detail.png', fullPage: true })
  await dialog.getByRole('button', { name: '放大查看', exact: true }).click()
  const imageDialog = page.getByRole('dialog', { name: '历史画面查看' })
  await expect(imageDialog.getByRole('img', { name: '历史检测关键画面' })).toBeVisible()
  await imageDialog.getByRole('button', { name: '放大画面', exact: true }).click()
  await expect(imageDialog).toContainText('125%')
  const viewer = imageDialog.locator('.detection-viewer')
  await viewer.hover()
  await page.mouse.wheel(0, -120)
  await expect(imageDialog).toContainText('144%')
  const bounds = await viewer.boundingBox()
  expect(bounds).not.toBeNull()
  await page.mouse.move(bounds!.x + bounds!.width / 2, bounds!.y + bounds!.height / 2)
  await page.mouse.down()
  await page.mouse.move(bounds!.x + bounds!.width / 2 + 50, bounds!.y + bounds!.height / 2 + 30)
  await page.mouse.up()
  await expect(imageDialog.locator('svg[role="img"]')).toHaveAttribute('style', /translate\(50px, 30px\)/)
  await imageDialog.getByRole('button', { name: '适应窗口' }).click()
  await expect(imageDialog).toContainText('100%')
  await page.screenshot({ path: 'var/verification/detection-evidence-expanded.png', fullPage: true })
  await page.keyboard.press('Escape')
  await expect(imageDialog).toHaveCount(0)
  await expect(dialog).toBeVisible()
  missing = true
  await dialog.getByRole('button', { name: /首次观测 · 帧 1/ }).click()
  await expect(dialog).toContainText('该关键记录已按保存策略清理')
  await expect(dialog.getByRole('img', { name: '历史检测关键画面' })).toHaveCount(0)
  await expect(dialog.getByLabel('历史类别数量')).toHaveCount(0)
  await dialog.getByRole('button', { name: '关闭', exact: true }).click()
  await expect(page).not.toHaveURL(/session=/)
})

test('retention settings retain failed edits, validate numbers and save only explicit settings', async ({
  page,
}) => {
  const settings = {
    revision: 1,
    enabled: true,
    save_images: true,
    retention_days: 30,
    max_storage_mb: 256,
    max_per_session: 100,
    interval_seconds: 2,
    used_bytes: 1024,
    event_count: 1,
  }
  let saved: Record<string, unknown> | undefined,
    fail = true
  await page.route('**/api/detection/**', (route) => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith('/records'))
      return route.fulfill({ json: { items: [], total: 0, page: 1, page_size: 20 } })
    if (path.endsWith('/record-policy')) {
      if (route.request().method() === 'GET') return route.fulfill({ json: settings })
      saved = route.request().postDataJSON()
      return fail
        ? route.fulfill({ status: 503, json: { message: '保存暂时失败' } })
        : route.fulfill({ json: settings })
    }
    return route.fulfill({ status: 404 })
  })
  await page.goto('/detection-records')
  await page.getByRole('button', { name: '保存策略', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '关键记录保存策略' })
  await expect(dialog.getByLabel('保存天数', { exact: true })).toHaveValue('30')
  await dialog.getByLabel('保存天数', { exact: true }).fill('')
  await dialog.getByLabel('保存天数', { exact: true }).blur()
  await expect(dialog.getByRole('button', { name: '保存策略', exact: true })).toBeDisabled()
  await dialog.getByLabel('保存天数', { exact: true }).fill('7')
  await dialog.getByLabel('保存天数', { exact: true }).blur()
  await dialog.getByRole('button', { name: '保存策略', exact: true }).click()
  await page.getByRole('button', { name: '确认', exact: true }).click()
  await expect(dialog).toContainText('保存暂时失败')
  await expect(dialog.getByLabel('保存天数', { exact: true })).toHaveValue('7')
  fail = false
  await dialog.getByRole('button', { name: '保存策略', exact: true }).click()
  await page.getByRole('button', { name: '确认', exact: true }).click()
  await expect(dialog).toHaveCount(0)
  expect(saved?.retention_days).toBe(7)
  expect(saved).not.toHaveProperty('used_bytes')
  expect(saved).not.toHaveProperty('event_count')
})
