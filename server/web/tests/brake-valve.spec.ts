import { singlePlanApplication, sessionContext, saveApplication } from './fixtures/detection-apps'
import {
  brakeValvePlugin as legacyBrakeValvePlugin,
  detectionPlugin,
} from './fixtures/scene-plugins'
import { test, expect, type Page } from '@playwright/test'
import type {
  Application,
  ApplicationInput,
  DetectionResult,
  Session,
} from '../src/features/detection/api'
import type { AssemblyConfig } from '../src/features/detection/plugins/brake-valve/brakeValve'

const brakeValvePlugin = {
  ...legacyBrakeValvePlugin,
  version: '1.2.0',
  config_version: 2,
  result_version: 2,
}
const category = {
  id: 'a'.repeat(32),
  name: 'A01',
  description: '阀体',
  color: '#2563eb',
  class_index: 0,
}
const second = {
  id: 'b'.repeat(32),
  name: 'A02',
  description: '盖板',
  color: '#25a76b',
  class_index: 1,
}
const timestamp = '2026-11-05T10:00:00Z'
const application = singlePlanApplication({
  id: '1'.repeat(32),
  name: '制动阀装配检查',
  project_id: '2'.repeat(32),
  revision: 1,
  created_at: timestamp,
  updated_at: timestamp,
  config: {
    name: '制动阀装配检查',
    project_id: '2'.repeat(32),
    model_id: '3'.repeat(32),
    station_id: 'station-01',
    source_id: '4'.repeat(32),
    plugin_id: 'brake_valve',
    plugin_config: {},
    confidence: 0.25,
    image_size: 640,
    device: 'auto',
    capture_fps: 3,
    capture_width: 1280,
    duration_seconds: 300,
    project_name: '制动阀',
    model_name: '装配检测 V1',
    model_sha256: '0'.repeat(64),
    station_name: '一号工位',
    source_name: '装配摄像头',
    plugin_name: '制动阀错漏装',
    plugin_version: '1.2.0',
    plugin_contract: brakeValvePlugin,
    task: 'detect',
    categories: [category, second],
  },
})
const jpeg =
  '/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAP//////////////////////////////////////////////////////////////////////////////////////2wBDAf//////////////////////////////////////////////////////////////////////////////////////wAARCAABAAEDASIAAhEBAxEB/8QAFQABAQAAAAAAAAAAAAAAAAAAAAf/xAAUEAEAAAAAAAAAAAAAAAAAAAAA/8QAFAEBAAAAAAAAAAAAAAAAAAAAAD/8QAFBEBAAAAAAAAAAAAAAAAAAAAAP/EABQRAQAAAAAAAAAAAAAAAAAAAAD/2gAMAwEAAhEDEQA/AH8Af//Z'
async function select(page: Page, label: string, option: string) {
  const control = page.getByLabel(label, { exact: true })
  await control.scrollIntoViewIfNeeded()
  await control.locator('.n-base-suffix').click()
  await page.locator('.n-base-select-option:visible').filter({ hasText: option }).click()
  await expect(control).toContainText(option)
  await page.getByRole('dialog').locator('.n-card-header').click()
  await expect(page.locator('.n-base-select-menu:visible')).toHaveCount(0)
}

test('configure assembly slots, draw position, arrange steps and retain saved rules on edit', async ({
  page,
}) => {
  test.setTimeout(60000)
  let app: Application | null = null
  const errors: string[] = []
  page.on('pageerror', (error) => errors.push(error.message))
  await page.route('**/api/**', (route) => {
    const path = new URL(route.request().url()).pathname
    if (path === '/api/projects')
      return route.fulfill({
        json: { items: [{ id: application.config.plans[0]!.project_id, name: '制动阀' }], total: 1 },
      })
    if (path.endsWith('/models'))
      return route.fulfill({
        json: {
          items: [{ id: application.config.plans[0]!.model_id, name: '装配检测 V1' }],
          total: 1,
        },
      })
    if (path.endsWith('/categories')) return route.fulfill({ json: [category, second] })
    if (path.endsWith('/plugins'))
      return route.fulfill({ json: [brakeValvePlugin, detectionPlugin] })
    if (path === '/api/stations' || path === '/api/stations/station-01') {
      const station = {
        id: 'station-01',
        name: '一号工位',
        online: true,
        sources: [{ id: application.config.plans[0]!.source_id, name: '装配摄像头', enabled: true }],
      }
      return route.fulfill({
        json: path === '/api/stations' ? { items: [station], total: 1 } : station,
      })
    }
    if (path.endsWith('/sessions')) return route.fulfill({ json: { items: [], total: 0 } })
    if (path === '/api/detection/apps' || path.endsWith(`/apps/${application.id}`)) {
      if (['PUT', 'POST'].includes(route.request().method())) {
        const values = route.request().postDataJSON() as ApplicationInput
        app = saveApplication(application, values)
        return route.fulfill({ json: app })
      }
      return route.fulfill({ json: { items: app ? [app] : [], total: app ? 1 : 0 } })
    }
    return route.fulfill({ status: 404 })
  })
  await page.goto('/detection')
  await page.getByRole('button', { name: '创建第一个应用' }).click()
  await page.getByRole('textbox', { name: '应用名称' }).fill(application.name)
  await select(page, '模型所属项目', '制动阀')
  await select(page, '模型版本', '装配检测 V1')
  await select(page, '场景插件', '制动阀错漏装 · 1.2.0')
  await select(page, '执行工位', '一号工位 · 在线')
  await select(page, '视频源', '装配摄像头')
  await expect(page.getByRole('button', { name: '保存应用' })).toBeDisabled()
  await page.getByRole('button', { name: '添加零件', exact: true }).click()
  await page.getByRole('textbox', { name: '零件名称', exact: true }).fill('阀体')
  await select(page, '零件模型类别', 'A01 · 阀体')
  // A browser-generated reference image exercises the actual pointer annotation flow.
  const png = await page.evaluate(() => {
    const canvas = document.createElement('canvas')
    canvas.width = 640
    canvas.height = 360
    const context = canvas.getContext('2d')!
    context.fillStyle = '#d8e0e9'
    context.fillRect(0, 0, 640, 360)
    context.fillStyle = '#65788e'
    context.fillRect(192, 108, 128, 72)
    return canvas.toDataURL('image/png').split(',')[1]!
  })
  await page
    .getByLabel('安装位置参考图', { exact: true })
    .setInputFiles({
      name: 'reference.png',
      mimeType: 'image/png',
      buffer: Buffer.from(png, 'base64'),
    })
  const canvas = page.getByLabel('绘制零件安装位置', { exact: true })
  await expect(canvas).toBeVisible()
  await canvas.scrollIntoViewIfNeeded()
  const rect = (await canvas.boundingBox())!
  await page.mouse.move(rect.x + rect.width * 0.3, rect.y + rect.height * 0.3)
  await page.mouse.down()
  await page.mouse.move(rect.x + rect.width * 0.5, rect.y + rect.height * 0.5, { steps: 4 })
  await page.mouse.up()
  await expect(page.getByRole('textbox', { name: '安装位置宽度' })).toHaveValue('20.00')
  await page.getByRole('button', { name: '添加步骤', exact: true }).click()
  await page.getByRole('textbox', { name: '步骤 1 名称', exact: true }).fill('安装阀体')
  await select(page, '步骤 1 必装零件', '阀体')
  await expect(page.getByRole('button', { name: '保存应用' })).toBeEnabled()
  await page.getByRole('button', { name: '添加零件', exact: true }).click()
  await page.getByRole('textbox', { name: '零件名称', exact: true }).fill('盖板')
  await select(page, '零件模型类别', 'A02 · 盖板')
  for (const [name, value] of [
    ['左侧位置', '25'],
    ['顶部位置', '25'],
    ['宽度', '40'],
    ['高度', '40'],
  ])
    await page.getByRole('textbox', { name: `安装位置${name}` }).fill(value!)
  await page.getByRole('button', { name: '添加步骤', exact: true }).click()
  await page.getByRole('textbox', { name: '步骤 2 名称', exact: true }).fill('安装盖板')
  await select(page, '步骤 2 必装零件', '盖板')
  await page.getByRole('button', { name: '添加覆盖关系' }).click()
  await select(page, '覆盖关系 1 覆盖件', '盖板')
  await select(page, '覆盖关系 1 被覆盖件', '阀体')
  await page.getByRole('button', { name: '上移步骤 2', exact: true }).click()
  await expect(page.getByRole('button', { name: '保存应用' })).toBeDisabled()
  await expect(
    page.getByText('覆盖件必须在被覆盖零件之后的步骤安装，请检查步骤顺序。'),
  ).toBeVisible()
  await page.getByRole('button', { name: '下移步骤 1', exact: true }).click()
  await select(page, '装配判定方式', '持续检查')
  await select(page, '场景插件', '通用目标检测 · 1.1.0')
  await expect(page.getByText('此场景无需额外配置。')).toBeVisible()
  await select(page, '场景插件', '制动阀错漏装 · 1.2.0')
  await expect(page.getByRole('textbox', { name: '步骤 2 名称', exact: true })).toHaveValue(
    '安装盖板',
  )
  await expect(page.getByRole('button', { name: '保存应用' })).toBeEnabled()
  await page.screenshot({ path: 'var/verification/brake-valve-configuration.png', fullPage: true })
  await page.getByRole('button', { name: '保存应用' }).click()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  const saved = (app as unknown as Application).config.plans[0]!
    .plugin_config as unknown as AssemblyConfig
  expect(saved.parts).toHaveLength(2)
  expect(saved.mode).toBe('continuous')
  expect(saved.parts[0]!.box[2]).toBeCloseTo(0.2, 2)
  expect(saved.steps).toHaveLength(2)
  expect(saved.covers[0]).toEqual({ covering: saved.parts[1]!.id, covered: saved.parts[0]!.id })
  await page.getByRole('button', { name: '配置', exact: true }).click()
  await expect(page.getByRole('textbox', { name: '步骤 2 名称', exact: true })).toHaveValue(
    '安装盖板',
  )
  await expect(page.getByRole('textbox', { name: '零件名称', exact: true })).toHaveValue('阀体')
  await expect(page.getByLabel('装配判定方式', { exact: true })).toContainText('持续检查')
  await page.getByRole('button', { name: '保存应用' }).click()
  expect((app as unknown as Application).config.plans[0]!.plugin_config).toEqual(saved)
  expect(errors).toEqual([])
})

test('assembly verdict is tied to completed session and clears for next product', async ({
  page,
}) => {
  let run: Session = {
    id: '5'.repeat(32),
    app_id: application.id,
    app_revision: 1,
    station_id: 'station-01',
    source_id: application.config.plans[0]!.source_id,
    station_revision: 1,
    state: 'running',
    error: '',
    processed: 3,
    expires_at: Date.now() / 1000 + 300,
    created_at: timestamp,
    updated_at: timestamp,
    context: sessionContext(application),
    last_result: {},
  }
  const result: DetectionResult = {
    session_id: run.id,
    station_id: run.station_id,
    source_id: run.source_id,
    app_revision: 1,
    station_revision: 1,
    plugin_result_version: 2,
    sequence: 3,
    width: 1,
    height: 1,
    elapsed_ms: 20,
    image_remaining_ms: 8000,
    evaluated_at: timestamp,
    detections: [],
    jpeg_base64: jpeg,
    scene: {
      outcome: 'incomplete',
      terminal: false,
      message: '等待盖板',
      counts: {},
      details: {
        kind: 'brake_valve',
        step_name: '安装盖板',
        confirm_hits: 1,
        confirm_frames: 3,
        elapsed_seconds: 2,
        timeout_seconds: 30,
        parts: [
          { id: 'a', name: '阀体', state: 'covered', covering: 'b', confirmed: true },
          { id: 'b', name: '盖板', state: 'visible', confirmed: false },
        ],
        completed: [{ id: 's1', name: '安装阀体', sequence: 1 }],
      },
    },
  }
  let live = true
  await page.route('**/api/detection/**', (route) => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith('/apps')) return route.fulfill({ json: { items: [application], total: 1 } })
    if (path.endsWith('/latest'))
      return route.fulfill({
        json: live && run.state === 'running' ? { ...result, session_id: run.id } : null,
      })
    if (path.endsWith('/sessions')) {
      if (route.request().method() === 'POST') {
        run = { ...run, id: '6'.repeat(32), state: 'waiting', last_result: {}, processed: 0 }
        live = false
        return route.fulfill({ json: run })
      }
      return route.fulfill({ json: { items: [run], total: 1 } })
    }
    return route.fulfill({ status: 404 })
  })
  await page.goto('/detection')
  const panel = page.getByRole('region', { name: '装配检查结果' })
  await expect(panel).toContainText('装配检查进行中')
  await expect(panel).toContainText('由 盖板 覆盖')
  live = false
  await expect(panel).toHaveCount(0)
  live = true
  await expect(panel).toBeVisible()
  run = {
    ...run,
    state: 'completed',
    last_result: {
      ...result,
      scene: { ...result.scene, outcome: 'pass', terminal: true, message: '本件产品通过全部步骤' },
    },
  }
  await expect(panel).toContainText('本件检查通过')
  await expect(panel).toContainText('会话记录')
  await page.screenshot({ path: 'var/verification/brake-valve-result.png', fullPage: true })
  await page.getByRole('button', { name: '启动检测' }).click()
  await expect(panel).toHaveCount(0)
  await expect(
    page.getByText('等待有效装配观测。实时结果过期或画面中断时，不显示上一帧的装配状态。'),
  ).toBeVisible()
})

test('continuous assembly shows revoked evidence, clears stale output and labels stopped history', async ({
  page,
}) => {
  const run: Session = {
    id: 'continuous',
    app_id: application.id,
    app_revision: 1,
    station_id: 'station-01',
    source_id: application.config.plans[0]!.source_id,
    station_revision: 1,
    state: 'running',
    error: '',
    processed: 6,
    expires_at: 0,
    created_at: timestamp,
    updated_at: timestamp,
    context: sessionContext(application),
    last_result: {},
  }
  const packet: DetectionResult = {
    session_id: run.id,
    station_id: run.station_id,
    source_id: run.source_id,
    app_revision: 1,
    station_revision: 1,
    plugin_result_version: 2,
    sequence: 6,
    width: 1,
    height: 1,
    elapsed_ms: 1,
    image_remaining_ms: 8000,
    evaluated_at: timestamp,
    detections: [],
    judgment: { version: 1, scope: 'current', outcome: 'pass' },
    scene: {
      outcome: 'pass',
      terminal: false,
      message: '正在持续复核',
      counts: {},
      details: {
        kind: 'brake_valve',
        mode: 'continuous',
        step_name: '安装盖板',
        confirm_hits: 3,
        confirm_frames: 3,
        elapsed_seconds: 1,
        timeout_seconds: 30,
        parts: [
          {
            id: 'a',
            name: '内部零件',
            state: 'covered',
            covering: 'b',
            confirmed: true,
            confirmed_sequence: 3,
            direct_hits: 0,
            revoked_reason: '',
          },
          {
            id: 'b',
            name: '盖板',
            state: 'visible',
            confirmed: true,
            confirmed_sequence: 6,
            direct_hits: 3,
            revoked_reason: '',
          },
        ],
        completed: [
          { id: 's1', name: '安装内部零件', sequence: 3 },
          { id: 's2', name: '安装盖板', sequence: 6 },
        ],
      },
    },
  }
  let latest: DetectionResult | null = packet
  await page.route('**/api/detection/**', (route) => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith('/apps')) return route.fulfill({ json: { items: [application], total: 1 } })
    if (path.endsWith('/sessions')) return route.fulfill({ json: { items: [run], total: 1 } })
    if (path.endsWith('/latest')) return route.fulfill({ json: latest })
    if (path.endsWith('/stop')) {
      run.state = 'stopped'
      run.last_result = packet
      run.judgment = { version: 1, scope: 'historical', outcome: 'pass' }
      return route.fulfill({ json: run })
    }
    return route.fulfill({ status: 404 })
  })
  await page.goto('/detection')
  const panel = page.getByRole('region', { name: '装配检查结果' })
  await expect(panel).toContainText('装配持续检查中')
  await expect(panel).toContainText('最近直接确认：帧 3')
  await expect(panel).toContainText('不代表当前仍符合要求')
  await expect(page.locator('.judgment-summary')).toContainText('检测中')
  latest = {
    ...packet,
    judgment: { version: 1, scope: 'current', outcome: 'incomplete' },
    scene: {
      ...packet.scene,
      outcome: 'incomplete',
      details: {
        ...packet.scene.details,
        confirm_hits: 0,
        parts: [
          {
            id: 'a',
            name: '内部零件',
            state: 'unconfirmed',
            confirmed: false,
            confirmed_sequence: null,
            direct_hits: 0,
            revoked_reason: 'empty',
          },
        ],
      },
    },
  }
  await expect(panel).toContainText('空位证据已撤销')
  await expect(panel).not.toContainText('最近直接确认：帧 3')
  await expect(page.locator('.judgment-summary')).toContainText('当前判定 · 待确认')
  latest = null
  await expect(panel).toHaveCount(0)
  await expect(page.locator('.judgment-summary')).toContainText('暂无有效判定')
  await page.getByRole('button', { name: '停止检测' }).click()
  await expect(page.locator('.judgment-summary')).toContainText('历史观测')
  await expect(panel).toContainText('未完成最终判定')
  await expect(panel).not.toContainText('本件检查通过')
})
