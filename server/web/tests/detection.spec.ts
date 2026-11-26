import { singlePlanApplication, sessionContext, saveApplication } from './fixtures/detection-apps'
import { detectionPlugin } from './fixtures/scene-plugins'
import { expect, test } from '@playwright/test'
import { readFileSync } from 'node:fs'
import { pacePreview } from './preview-stream'
import type { Application, ApplicationInput, DetectionResult, Session } from '../src/features/detection/api'

// These tests exercise exact result-frame pairing; continuous video has its own tests.
test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => sessionStorage.setItem('detection.display', 'result'))
})

test('continuous video survives slow detection replies and result mode retains exact boxes', async ({ page }) => {
  await pacePreview(page)
  const movie = readFileSync(new URL('./fixtures/preview.mp4', import.meta.url))
  const modes: string[] = []
  let stopped = false
  await page.route('**/api/**', async route => {
    const url = new URL(route.request().url()), path = url.pathname
    if (path.endsWith('/preview/video')) return route.fulfill({body: movie, contentType: 'video/mp4'})
    if (path.endsWith('/apps')) return route.fulfill({json: {items: [application], total: 1}})
    if (path.endsWith('/sessions')) return stopped
      ? route.fulfill({status:503,json:{message:'Session refresh unavailable'}})
      : route.fulfill({json: {items: [record],total:1}})
    if (path.endsWith('/stop')) {stopped=true;return route.fulfill({json:{...record,state:'stopped'}})}
    if (path.endsWith('/latest')) {
      const image = url.searchParams.get('image')
      modes.push(image ?? '')
      if (image === 'false') await new Promise(resolve => setTimeout(resolve, 1200))
      return route.fulfill({json: {...packet,jpeg_base64:image==='false'?undefined:packet.jpeg_base64}}).catch(()=>{})
    }
    return route.fulfill({status:404})
  })
  await page.goto('/detection')
  await page.getByRole('button',{name:'实时视频',exact:true}).click()
  const video=page.getByRole('img',{name:'检测应用实时视频'})
  await expect(video).toBeVisible()
  const before=await video.evaluate((element:HTMLVideoElement)=>element.currentTime)
  await expect.poll(()=>video.evaluate((element:HTMLVideoElement)=>element.currentTime)).toBeGreaterThan(before+0.5)
  expect(modes).toContain('false')
  await expect(page.locator('[data-detection-box]')).toHaveCount(0)
  await page.getByRole('button',{name:'检测结果帧',exact:true}).click()
  await expect(page.getByRole('img',{name:'实时检测结果画面'})).toBeVisible()
  await expect(page.locator('[data-detection-box]')).toHaveCount(1)
  await expect(page.locator('.preview-screen video')).toHaveCount(0)
  await page.getByRole('button',{name:'实时视频',exact:true}).click()
  await expect(video).toBeVisible()
  await page.getByRole('button',{name:'停止检测',exact:true}).click()
  await expect(page.locator('.preview-screen video')).toHaveCount(0)
  await expect(page.getByRole('button',{name:'启动检测',exact:true})).toBeVisible()
  await expect(page.getByText('Session refresh unavailable', {exact:true}).first()).toBeVisible()
})

test('continuous video pauses when session status is unavailable and resumes after recovery', async ({ page }) => {
  await pacePreview(page)
  const movie = readFileSync(new URL('./fixtures/preview.mp4', import.meta.url))
  let unavailable = false
  await page.route('**/api/**', route => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith('/preview/video')) return route.fulfill({body:movie,contentType:'video/mp4'})
    if (path.endsWith('/apps')) return route.fulfill({json:{items:[application],total:1}})
    if (path.endsWith('/sessions')) return unavailable
      ? route.fulfill({status:503,json:{message:'Session refresh unavailable'}})
      : route.fulfill({json:{items:[record],total:1}})
    if (path.endsWith('/latest')) return route.fulfill({json:packet})
    return route.fulfill({status:404})
  })
  await page.goto('/detection')
  await page.getByRole('button',{name:'实时视频',exact:true}).click()
  await expect(page.getByRole('img',{name:'检测应用实时视频'})).toBeVisible()
  unavailable = true
  await expect(page.locator('.preview-screen video')).toHaveCount(0)
  unavailable = false
  await expect(page.getByRole('img',{name:'检测应用实时视频'})).toBeVisible()
})

const projectId = '1'.repeat(32), modelId = '2'.repeat(32), sourceId = '3'.repeat(32), appId = '4'.repeat(32), runId = '5'.repeat(32), categoryId = '6'.repeat(32)
const category = { id: categoryId, name: 'valve', description: '阀体', color: '#5aabff', class_index: 0 }
const timestamp = '2026-11-05T02:00:00Z'
const application = singlePlanApplication({
  id: appId, project_id: projectId, name: '装配工位实时检测', revision: 1, created_at: timestamp, updated_at: timestamp,
  config: { name: '装配工位实时检测', project_id: projectId, model_id: modelId, station_id: 'station-01', source_id: sourceId,
    plugin_id: 'object_detection', plugin_config: {}, confidence: 0.25, image_size: 640, device: 'auto', capture_fps: 3, capture_width: 1280, duration_seconds: 300,
    project_name: '制动阀', model_name: '阀体检测 V2', model_sha256: 'a'.repeat(64), station_name: '一号工位', source_name: '装配摄像头', plugin_name: '通用目标检测', plugin_version: '1.1.0', plugin_contract: detectionPlugin, task: 'detect', categories: [category] },
})
const record: Session = { id: runId, app_id: appId, app_revision: 1, station_id: 'station-01', source_id: sourceId, station_revision: 2,
  state: 'running', error: '', processed: 12, expires_at: Date.now()/1000 + 300, created_at: timestamp, updated_at: timestamp, context: sessionContext(application), last_result: {} }
const packet: DetectionResult = { session_id: runId, station_id: 'station-01', source_id: sourceId, app_revision: 1, station_revision: 2,
  plugin_result_version: 1, sequence: 24, width: 640, height: 480, elapsed_ms: 18, image_remaining_ms: 8000, evaluated_at: timestamp,
  detections: [{ category_id: categoryId, confidence: 0.94, x: 0.25, y: 0.25, width: 0.4, height: 0.4 }],
  scene: { outcome: 'observed', message: '本帧识别结果，不作装配合格判定', counts: { [categoryId]: 1 } },
  jpeg_base64: '/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAP//////////////////////////////////////////////////////////////////////////////////////2wBDAf//////////////////////////////////////////////////////////////////////////////////////wAARCAABAAEDASIAAhEBAxEB/8QAFQABAQAAAAAAAAAAAAAAAAAAAAf/xAAUEAEAAAAAAAAAAAAAAAAAAAAA/8QAFAEBAAAAAAAAAAAAAAAAAAAAAP/EABQRAQAAAAAAAAAAAAAAAAAAAAD/2gAMAwEAAhEDEQA/AH8Af//Z',
}

test('session memory keeps observed objects after disappearance and clears for a new session', async ({ page }) => {
  const manifest = { ...detectionPlugin, version: '1.2.0', result_version: 2,
    capabilities: { ...detectionPlugin.capabilities, stateful: true } }
  let current: Session = { ...record, context: { ...record.context, plugin_version: '1.2.0', plugin_contract: manifest } }
  let latest: DetectionResult = { ...packet, plugin_result_version: 2,
    scene: { outcome: 'observed', message: '本轮见过即保留', counts: { [categoryId]: 1 },
      details: { aggregation: 'session_peak', observed: [{ id: categoryId, name: '阀体', count: 1 }] } } }
  await page.route('**/api/detection/**', route => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith('/apps')) return route.fulfill({ json: { items: [application], total: 1 } })
    if (path.endsWith('/sessions')) return route.fulfill({ json: { items: [current], total: 1 } })
    if (path.endsWith('/latest')) return route.fulfill({ json: latest })
    if (path.endsWith('/stop')) {
      current = { ...current, state: 'stopped', last_result: latest }
      return route.fulfill({ json: current })
    }
    return route.fulfill({ status: 404 })
  })
  await page.goto('/detection')
  const memory = page.getByRole('region', { name: '零件检测清单' })
  await expect(memory).toContainText('阀体已检测')
  await expect(page.locator('[data-detection-box]')).toHaveCount(1)
  latest = { ...latest, sequence: 25, detections: [] }
  await expect(page.locator('.detection-stats')).toContainText('本帧 0 个目标')
  await expect(page.locator('[data-detection-box]')).toHaveCount(0)
  await expect(memory).toContainText('阀体已检测')
  await expect(page.getByRole('region', { name: '零件检测清单' }).getByLabel('已检测', { exact: true })).toHaveCount(1)
  await page.getByRole('button', { name: '停止检测', exact: true }).click()
  await expect(memory).toContainText('该记录保存的检测状态')
  await expect(memory).toContainText('阀体已检测')
  current = { ...current, id: '9'.repeat(32), state: 'running', last_result: {} }
  latest = { ...latest, session_id: current.id, sequence: 1,
    scene: { outcome: 'observed', message: '', counts: { [categoryId]: 0 },
      details: { aggregation: 'session_peak', observed: [] } } }
  await page.reload()
  await expect(memory).toContainText('未检测到')
  await expect(memory).not.toContainText('阀体已检测')
})

for (const complete of [false, true]) {
  test(`generic checklist stays live and only shows ${complete ? 'OK' : 'NG'} after completion`, async ({ page }) => {
    const categories = [...record.context.categories, { id: 'spring', name: 'spring', description: '弹簧', class_index: 1, color: '#22845c' }]
    const manifest = { ...detectionPlugin, version: '1.3.0', api_version: 3, result_version: 3, capabilities: { stateful: true, can_complete: true, inputs: ['detections'] } }
    let current: Session = { ...record, judgment: { version: 1, scope: 'none', outcome: 'unknown' }, context: { ...record.context, categories, plugin_version: '1.3.0', plugin_contract: manifest } }
    let latest: DetectionResult | null = null
    await page.route('**/api/detection/**', route => {
      const path = new URL(route.request().url()).pathname
      if (path.endsWith('/apps')) return route.fulfill({ json: { items: [application], total: 1 } })
      if (path.endsWith('/sessions')) return route.fulfill({ json: { items: [current], total: 1 } })
      if (path.endsWith('/latest')) return route.fulfill({ json: latest })
      if (path.endsWith('/stop')) {
        const judgment = { version: 1 as const, scope: 'final' as const, outcome: complete ? 'pass' as const : 'fail' as const }
        current = { ...current, state: 'completed', judgment, last_result: { ...latest!, judgment, scene: { ...latest!.scene, terminal: true } } }
        return route.fulfill({ json: current })
      }
      return route.fulfill({ status: 404 })
    })
    await page.setViewportSize({ width: 1920, height: 1080 })
    await page.goto('/detection')
    const checklist = page.getByRole('region', { name: '零件检测清单' })
    const summary = page.getByLabel('检测结果面板').locator('.judgment-summary')
    await expect(checklist.getByLabel('未检测到', { exact: true })).toHaveCount(2)
    latest = { ...packet, plugin_result_version: 3, judgment: { version: 1, scope: 'current', outcome: 'fail' },
      scene: { outcome: 'fail', terminal: false, message: 'NG · 未检测到：弹簧', counts: { [categoryId]: 1, spring: 0 }, details: { aggregation: 'session_peak', missing: ['弹簧'] } } }
    await expect(summary).toContainText('检测中')
    await expect(summary).not.toContainText(/OK|NG/)
    await expect(page.getByLabel('检测结果面板')).not.toContainText('本帧目标')
    await expect(page.getByLabel('检测结果面板')).not.toContainText('关闭页面不会停止检测')
    await expect(checklist.getByLabel('已检测', { exact: true })).toHaveCount(1)
    await expect(checklist.getByLabel('未检测到', { exact: true })).toHaveCount(1)
    const rows = await checklist.locator('li').evaluateAll(elements => elements.map(element => { const r = element.getBoundingClientRect(); return { x: r.x, y: r.y } }))
    expect(rows[0].x).toBe(rows[1].x)
    expect(rows[1].y).toBeGreaterThan(rows[0].y)
    if (complete) {
      latest = { ...latest, sequence: latest.sequence + 1, detections: [], judgment: { version: 1, scope: 'current', outcome: 'pass' },
        scene: { outcome: 'pass', terminal: false, message: 'OK · 全部零件已检测到', counts: { [categoryId]: 1, spring: 1 }, details: { aggregation: 'session_peak', missing: [] } } }
      await expect(checklist.getByLabel('已检测', { exact: true })).toHaveCount(2)
      await expect(summary).toContainText('检测中')
      await expect(summary).not.toContainText(/OK|NG/)
    }
    await page.screenshot({ path: `var/verification/generic-detection-running-${complete}.png` })
    await page.getByRole('button', { name: '停止检测', exact: true }).click()
    await expect(summary).toContainText('最终结果')
    await expect(summary).toContainText(complete ? 'OK' : 'NG')
    if (!complete) await expect(summary).toContainText('未检测到：弹簧')
    await expect(checklist.getByLabel('已检测', { exact: true })).toHaveCount(complete ? 2 : 1)
    await page.screenshot({ path: `var/verification/generic-detection-final-${complete ? 'ok' : 'ng'}.png` })
  })
}

test('create application, retry start safely, inspect detections, stop and delete', async ({ page }) => {
  let app: Application | null = null, run: Session | null = null
  const starts: string[] = [], errors: string[] = []
  page.on('pageerror', error => errors.push(error.message))
  await page.route('**/api/**', route => {
    const path = new URL(route.request().url()).pathname
    if (path === '/api/projects') return route.fulfill({ json: { items: [{ id: projectId, name: '制动阀' }], total: 1 } })
    if (path.endsWith('/models')) return route.fulfill({ json: { items: [{ id: modelId, name: '阀体检测 V2' }], total: 1 } })
    if (path === '/api/stations' || path === '/api/stations/station-01') {
      const station = { id: 'station-01', name: '一号工位', online: true, sources: [{ id: sourceId, name: '装配摄像头', enabled: true }] }
      return route.fulfill({ json: path === '/api/stations' ? { items: [station], total: 1 } : station })
    }
    if (path.endsWith('/plugins')) return route.fulfill({ json: [detectionPlugin] })
    if (path === '/api/detection/apps') {
      if (route.request().method() === 'POST') {
        const body: ApplicationInput = route.request().postDataJSON()
        app = saveApplication(application, body)
        return route.fulfill({ status: 201, json: app })
      }
      return route.fulfill({ json: { items: app ? [app] : [], total: app ? 1 : 0 } })
    }
    if (path.endsWith('/latest')) return route.fulfill({ json: run?.state === 'running' ? packet : null })
    if (path.endsWith('/stop')) { run = { ...record, state: 'stopped', error: '用户已停止检测', last_result: packet }; return route.fulfill({ json: run }) }
    if (path.endsWith('/sessions')) {
      if (route.request().method() === 'POST') {
        starts.push(route.request().postDataJSON().request_id)
        if (starts.length === 1) return route.fulfill({ status: 503, json: { message: '暂时无法启动，请重试' } })
        run = { ...record }
        return route.fulfill({ json: run, status: 201 })
      }
      return route.fulfill({ json: { items: run ? [run] : [], total: run ? 1 : 0 } })
    }
    if (path.endsWith(`/${appId}`) && route.request().method() === 'DELETE') { app = null; return route.fulfill({ status: 204 }) }
    return route.fulfill({ status: 404 })
  })
  await page.goto('/detection')
  await page.getByRole('button', { name: '创建第一个应用' }).click()
  const dialog = page.getByRole('dialog', { name: '创建检测应用' })
  await expect(dialog.getByRole('button', { name: '保存应用' })).toBeDisabled()
  await dialog.getByRole('textbox', { name: '应用名称' }).fill(application.name)
  await dialog.getByText('现场通信接入（上位机对接时查看）', { exact: true }).click()
  await expect(dialog.getByRole('textbox', { name: '应用调用标识', exact: true })).toHaveValue(/^app_[0-9a-f]{16}$/)
  await dialog.getByRole('textbox', { name: '应用调用标识', exact: true }).fill('VALVE_A')
  await dialog.getByLabel('模型所属项目', { exact: true }).click()
  await page.getByText('制动阀', { exact: true }).click()
  await dialog.getByLabel('模型版本', { exact: true }).click()
  await page.getByText('阀体检测 V2', { exact: true }).click()
  await dialog.getByLabel('执行工位', { exact: true }).click()
  await page.getByText('一号工位 · 在线', { exact: true }).click()
  await dialog.getByLabel('视频源', { exact: true }).click()
  await page.getByText('装配摄像头', { exact: true }).click()
  await expect(dialog.getByRole('button', { name: '保存应用' })).toBeEnabled()
  await page.screenshot({ path: 'var/verification/detection-create.png', fullPage: true })
  await dialog.getByRole('button', { name: '保存应用' }).click()
  await expect(dialog).toHaveCount(0)
  await expect(page.getByText('上位机指令码：VALVE_A', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: '启动检测' }).click()
  await expect(page.getByRole('alert')).toContainText('暂时无法启动')
  await page.getByRole('button', { name: '启动检测' }).click()
  await expect(page.getByRole('img', { name: '实时检测结果画面' })).toBeVisible()
  expect(starts[0]).toBe(starts[1])
  await expect(page.locator('[data-detection-box]')).toHaveCount(1)
  await expect(page.getByRole('region', { name: '零件检测清单' }).getByLabel('已检测', { exact: true })).toHaveCount(1)
  await expect(page.getByRole('button', { name: '删除应用' })).toBeDisabled()
  await page.setViewportSize({ width: 1440, height: 1000 })
  await page.screenshot({ path: 'var/verification/detection-workspace.png', fullPage: true })
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  await page.getByRole('button', { name: '停止检测' }).click()
  await expect(page.getByRole('img', { name: '实时检测结果画面' })).toHaveCount(0)
  await expect(page.locator('.session-history')).toContainText('已停止')
  await page.getByRole('button', { name: '删除应用' }).click()
  await page.getByRole('button', { name: '确认', exact: true }).click()
  await expect(page.getByText('从模型到现场检测', { exact: true })).toBeVisible()
  expect(errors).toEqual([])
})

test('stale or wrong-session results are cleared and history pages retain stop control', async ({ page }) => {
  let latest: DetectionResult | null = packet, stopped = false
  await page.route('**/api/detection/**', route => {
    const url = new URL(route.request().url()), path = url.pathname
    if (path.endsWith('/apps')) return route.fulfill({ json: { items: [application], total: 1 } })
    if (path.endsWith('/latest')) return route.fulfill({ json: latest })
    if (path.endsWith('/stop')) { stopped = true; return route.fulfill({ json: { ...record, state: 'stopped' } }) }
    if (path.endsWith('/sessions')) return route.fulfill({ json: {
      items: url.searchParams.get('page') === '2' ? [{ ...record, id: '7'.repeat(32), state: 'stopped', processed: 100 }] : [{ ...record, state: stopped ? 'stopped' : 'running' }], total: 21,
    } })
    return route.fulfill({ status: 404 })
  })
  await page.goto('/detection')
  await expect(page.getByRole('img', { name: '实时检测结果画面' })).toBeVisible()
  latest = { ...packet, session_id: '8'.repeat(32) }
  await expect(page.getByText('结果版本与当前会话不匹配，已停止显示。', { exact: true }).first()).toBeVisible()
  await expect(page.getByRole('img', { name: '实时检测结果画面' })).toHaveCount(0)
  latest = null
  await expect(page.getByText('等待新的检测结果', { exact: true })).toBeVisible()
  await page.locator('.session-history').getByRole('button', { name: '下一页' }).click()
  await expect(page.locator('.session-history')).toContainText('100 帧')
  await expect(page.getByRole('button', { name: '停止检测' })).toBeVisible()
  await page.getByRole('button', { name: '停止检测' }).click()
  expect(stopped).toBe(true)
  await expect(page.getByRole('button', { name: '启动检测' })).toBeVisible()
})

test('live image and judgment expire locally while the next request is stalled', async ({ page }) => {
  let calls = 0
  let release!: () => void
  const blocked = new Promise<void>(resolve => { release = resolve })
  await page.route('**/api/detection/**', async route => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith('/apps')) return route.fulfill({ json: { items: [application], total: 1 } })
    if (path.endsWith('/sessions')) return route.fulfill({ json: { items: [record], total: 1 } })
    if (path.endsWith('/latest')) {
      calls++
      if (calls > 1) await blocked
      return route.fulfill({ json: { ...packet, image_remaining_ms: calls === 1 ? 1000 : 8000, sequence: calls === 1 ? 24 : 25,
        judgment: { version: 1, scope: 'current', outcome: 'pass' } } })
    }
    return route.fulfill({ status: 404 })
  })
  try {
    await page.goto('/detection')
    await expect(page.getByRole('img', { name: '实时检测结果画面' })).toBeVisible()
    await expect(page.locator('.judgment-summary')).toContainText('检测中')
    await expect.poll(() => calls).toBe(2)
    await expect(page.getByRole('img', { name: '实时检测结果画面' })).toHaveCount(0, { timeout: 1800 })
    await expect(page.getByRole('region', { name: '零件检测清单' }).getByLabel('已检测', { exact: true })).toHaveCount(0)
    await expect(page.locator('.judgment-summary')).toContainText('暂无有效判定')
    await expect(page.getByText('实时结果已过期，等待新的检测画面。', { exact: true }).first()).toBeVisible()
    release()
    await expect(page.getByRole('img', { name: '实时检测结果画面' })).toBeVisible()
    await expect(page.locator('.detection-stats')).toContainText('帧号 25')
  } finally { release() }
})

test('repeated frames cannot renew validity and older sequence cannot replace a newer frame', async ({ page }) => {
  let latest = { ...packet, image_remaining_ms: 1000 }, calls = 0
  await page.route('**/api/detection/**', route => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith('/apps')) return route.fulfill({ json: { items: [application], total: 1 } })
    if (path.endsWith('/sessions')) return route.fulfill({ json: { items: [record], total: 1 } })
    if (path.endsWith('/latest')) { calls++; return route.fulfill({ json: latest }) }
    return route.fulfill({ status: 404 })
  })
  await page.goto('/detection')
  await expect(page.getByRole('img', { name: '实时检测结果画面' })).toBeVisible()
  latest = { ...packet, image_remaining_ms: 8000 }
  await expect.poll(() => calls).toBeGreaterThan(2)
  await expect(page.getByRole('img', { name: '实时检测结果画面' })).toHaveCount(0, { timeout: 1800 })
  await expect(page.getByText('实时结果已过期，等待新的检测画面。', { exact: true }).first()).toBeVisible()
  latest = { ...latest, sequence: 25 }
  await expect(page.getByRole('img', { name: '实时检测结果画面' })).toBeVisible()
  latest = { ...latest, sequence: 24 }
  await expect(page.getByText('检测结果的帧号或有效期无效，已停止显示。', { exact: true }).first()).toBeVisible()
  await expect(page.getByRole('img', { name: '实时检测结果画面' })).toHaveCount(0)
  latest = { ...latest, sequence: 26 }
  await expect(page.locator('.detection-stats')).toContainText('帧号 26')
})

test('a delayed reply consumes its remaining lifetime before it can be displayed', async ({ page }) => {
  let release!: () => void, requested = false, calls = 0
  const blocked = new Promise<void>(resolve => { release = resolve })
  await page.route('**/api/detection/**', async route => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith('/apps')) return route.fulfill({ json: { items: [application], total: 1 } })
    if (path.endsWith('/sessions')) return route.fulfill({ json: { items: [record], total: 1 } })
    if (path.endsWith('/latest')) {
      calls++; requested = true
      if (calls === 1) await blocked
      return route.fulfill({ json: { ...packet, image_remaining_ms: 500 } })
    }
    return route.fulfill({ status: 404 })
  })
  try {
    await page.goto('/detection')
    await expect.poll(() => requested).toBe(true)
    await page.waitForTimeout(700)
    release()
    await expect(page.getByText('实时结果已过期，等待新的检测画面。', { exact: true }).first()).toBeVisible()
    await expect.poll(() => calls).toBeGreaterThan(2)
    await expect(page.getByRole('img', { name: '实时检测结果画面' })).toHaveCount(0)
  } finally { release() }
})

test('successful stop cancels an outstanding frame even while session refresh is unavailable', async ({ page }) => {
  let release!: () => void, calls = 0, stopped = false, lateReply = false
  const blocked = new Promise<void>(resolve => { release = resolve })
  await page.route('**/api/detection/**', async route => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith('/apps')) return route.fulfill({ json: { items: [application], total: 1 } })
    if (path.endsWith('/sessions')) return stopped
      ? route.fulfill({ status: 503, json: { message: '会话状态暂时无法读取' } })
      : route.fulfill({ json: { items: [record], total: 1 } })
    if (path.endsWith('/stop')) { stopped = true; return route.fulfill({ json: { ...record, state: 'stopped' } }) }
    if (path.endsWith('/latest')) {
      calls++
      if (calls > 1) { await blocked; lateReply = true }
      return route.fulfill({ json: { ...packet, sequence: 24 + calls } })
    }
    return route.fulfill({ status: 404 })
  })
  try {
    await page.goto('/detection')
    await expect(page.getByRole('img', { name: '实时检测结果画面' })).toBeVisible()
    await expect.poll(() => calls).toBe(2)
    await page.getByRole('button', { name: '停止检测', exact: true }).click()
    await expect(page.getByText('会话状态暂时无法读取', { exact: true }).first()).toBeVisible()
    release()
    await expect.poll(() => lateReply).toBe(true)
    await page.waitForTimeout(500)
    await expect(page.getByRole('img', { name: '实时检测结果画面' })).toHaveCount(0)
    expect(calls).toBe(2)
  } finally { release() }
})

test('field replacement follows live session, clears old frames and leaves history selection under user control', async ({ page }) => {
  const old: Session = { ...record, context: { ...record.context, product_id: 'PART-A' } }
  const next: Session = { ...record, id: '7'.repeat(32), state: 'waiting', processed: 0,
    replaces_session_id: old.id, context: { ...record.context, product_id: 'PART-B' }, last_result: {} }
  const third: Session = { ...next, id: '8'.repeat(32), replaces_session_id: next.id,
    context: { ...record.context, product_id: 'PART-C' } }
  let items = [old], latestCalls: string[] = []
  await page.route('**/api/detection/**', route => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith('/apps')) return route.fulfill({ json: { items: [application], total: 1 } })
    if (path.endsWith('/sessions')) return route.fulfill({ json: { items, total: items.length } })
    if (path.endsWith('/latest')) {
      latestCalls.push(path)
      return route.fulfill({ json: items.length === 1 ? packet : null })
    }
    if (path.endsWith('/stop')) {
      third.state = 'stopped'
      return route.fulfill({ json: third })
    }
    return route.fulfill({ status: 404 })
  })
  await page.goto('/detection')
  await expect(page.getByRole('img', { name: '实时检测结果画面' })).toBeVisible()
  old.state = 'stopped'; old.end_reason = 'replaced'; old.replaced_by_session_id = next.id
  old.error = '新的检测请求已接替本次检测'; old.last_result = packet
  items = [next, old]
  await expect(page.getByText('所选会话：默认方案 · 产品 PART-B', { exact: true })).toBeVisible()
  await expect(page.getByRole('img', { name: '实时检测结果画面' })).toHaveCount(0)
  await expect.poll(() => latestCalls.some(path => path.includes(next.id))).toBe(true)
  await page.locator('.session-history button').filter({ hasText: 'PART-A' }).click()
  await expect(page.getByText('所选会话：默认方案 · 产品 PART-A', { exact: true })).toBeVisible()
  await expect(page.locator('.session-history')).toContainText('已被新检测接替')
  next.state = 'stopped'; next.end_reason = 'replaced'; next.replaced_by_session_id = third.id
  items = [third, next, old]
  await expect(page.locator('.session-history')).toContainText('PART-C')
  await expect(page.getByText('所选会话：默认方案 · 产品 PART-A', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: '查看当前检测' }).click()
  await expect(page.getByText('所选会话：默认方案 · 产品 PART-C', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: '停止检测' }).click()
  await expect(page.getByRole('button', { name: '启动检测' })).toBeEnabled()
})

test('live trained model and station run from the browser, survive navigation and stop cleanly', async ({ page, request }) => {
  test.skip(!process.env.IVISTEK_LIVE || !process.env.IVISTEK_DETECTION_PROJECT || !process.env.IVISTEK_TEST_STATION || !process.env.IVISTEK_TEST_VIDEO, 'Provide an isolated trained model project and station')
  test.setTimeout(60000)
  const projectId = process.env.IVISTEK_DETECTION_PROJECT!
  const project = await (await request.get(`/api/projects/${projectId}`)).json()
  const models = await (await request.get(`/api/projects/${projectId}/models`)).json()
  const model = models.items.find((item: { id: string }) => item.id === process.env.IVISTEK_DETECTION_MODEL) ?? models.items[0]
  expect(model).toBeTruthy()
  const stationPath = `/api/stations/${process.env.IVISTEK_TEST_STATION}`
  const original = await (await request.get(stationPath)).json()
  const sourceId = crypto.randomUUID().replaceAll('-', '')
  const name = `现场检测验收 ${Date.now()}`
  let appId = '', sessionId = ''
  const errors: string[] = []
  page.on('pageerror', error => errors.push(error.message))
  try {
    const configured = await request.put(`${stationPath}/configuration`, { data: {
      name: original.name, enabled: true, revision: original.revision, request_id: crypto.randomUUID(),
      sources: [{ id: sourceId, name: '检测联调视频', kind: 'file', address: process.env.IVISTEK_TEST_VIDEO, enabled: true, loop: true, preview_fps: 5, preview_width: 960 }],
    } })
    expect(configured.ok()).toBe(true)
    await expect.poll(async () => (await (await request.get(stationPath)).json()).config_state).toBe('applied')
    await page.goto('/detection')
    await page.getByRole('button', { name: '创建应用', exact: true }).click()
    const dialog = page.getByRole('dialog', { name: '创建检测应用' })
    await dialog.getByRole('textbox', { name: '应用名称' }).fill(name)
    await dialog.getByLabel('模型所属项目', { exact: true }).click()
    await page.getByText(project.name, { exact: true }).click()
    await dialog.getByLabel('模型版本', { exact: true }).click()
    await page.getByText(model.name, { exact: true }).click()
    await dialog.getByLabel('执行工位', { exact: true }).click()
    await page.getByText(`${original.name} · 在线`, { exact: true }).click()
    await dialog.getByLabel('视频源', { exact: true }).click()
    await page.getByText('检测联调视频', { exact: true }).click()
    await dialog.getByRole('button', { name: '保存应用' }).click()
    await expect(dialog).toHaveCount(0)
    const applications = await (await request.get('/api/detection/apps')).json()
    appId = applications.items.find((item: Application) => item.name === name).id
    await page.getByRole('button', { name: '启动检测' }).click()
    await expect(page.getByRole('img', { name: '实时检测结果画面' })).toBeVisible({ timeout: 30000 })
    const history = await (await request.get(`/api/detection/apps/${appId}/sessions`)).json()
    sessionId = history.items[0].id
    const latest = await (await request.get(`/api/detection/sessions/${sessionId}/latest`)).json()
    expect(latest.session_id).toBe(sessionId)
    expect(latest.scene.outcome).toBe('observed')
    expect(latest.width).toBeGreaterThan(0)
    await page.screenshot({ path: 'var/verification/detection-live.png', fullPage: true })
    await page.getByRole('link', { name: '项目管理', exact: true }).click()
    await expect.poll(async () => (await (await request.get(`/api/detection/sessions/${sessionId}`)).json()).processed).toBeGreaterThan(history.items[0].processed + 1)
    await page.getByRole('link', { name: '检测应用', exact: true }).click()
    await expect(page.getByRole('button', { name: '停止检测' })).toBeVisible()
    await page.getByRole('button', { name: '停止检测' }).click()
    await expect(page.getByRole('img', { name: '实时检测结果画面' })).toHaveCount(0)
    await expect(page.locator('.session-history')).toContainText('已停止')
    expect(errors).toEqual([])
  } finally {
    if (sessionId) await request.post(`/api/detection/sessions/${sessionId}/stop`)
    if (appId) {
      const app = await (await request.get(`/api/detection/apps/${appId}`)).json()
      await request.delete(`/api/detection/apps/${appId}`, { data: { revision: app.revision } })
    }
    const current = await (await request.get(stationPath)).json()
    const restored = await request.put(`${stationPath}/configuration`, { data: {
      name: original.name, enabled: original.enabled, revision: current.revision, request_id: crypto.randomUUID(),
      sources: original.sources.map((source: Record<string, unknown>) => {
        const value = { ...source, password: null }; delete (value as Record<string, unknown>).has_password; return value
      }),
    } })
    expect(restored.ok()).toBe(true)
  }
})
