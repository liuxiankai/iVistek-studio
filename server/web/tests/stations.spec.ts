import { expect, test } from '@playwright/test'
import { readFileSync } from 'node:fs'
import { pacePreview } from './preview-stream'
import type { Station, VideoSource } from '../src/features/stations/api'

const camera: VideoSource = {
  id: '1'.repeat(32), name: '装配工位摄像头', kind: 'rtsp', address: 'rtsp://192.168.1.20:554/stream',
  username: 'operator', has_password: true, enabled: true, loop: true, preview_fps: 5, preview_width: 960,
}
const record: Station = {
  id: 'station-assembly-01', name: '一号装配工位', hostname: 'ASSEMBLY-PC-01', os: 'Windows 11', agent_version: '0.1.0',
  enabled: true, online: true, last_seen: Date.now() / 1000, revision: 1, applied_revision: 1,
  config_state: 'applied', config_error: '', sources: [camera], statuses: [{ source_id: camera.id, state: 'idle', error: '', width: 0, height: 0 }],
}
const image = readFileSync(new URL('./fixtures/preview.mp4', import.meta.url))

test.beforeEach(async ({ page }) => { await pacePreview(page) })

test('configure station, retain password and request id on retry, preview then stop and inspect history', async ({ page }) => {
  let station = structuredClone(record), previews = 0
  const saves: { request_id: string; sources: (VideoSource & { password: string | null })[] }[] = []
  const errors: string[] = []
  page.on('pageerror', error => errors.push(error.message))
  await page.route('**/api/stations**', async route => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith('/preview/video')) {
      previews++
      station.statuses = [{ source_id: camera.id, state: 'live', error: '', width: 1920, height: 1080 }]
      return route.fulfill({ body: image, contentType: 'video/mp4', headers: { 'X-Frame-Sequence': String(previews) } })
    }
    if (path.endsWith('/configuration/history')) return route.fulfill({ json: { items: [{ revision: 2, name: station.name, enabled: true, sources: station.sources, created_at: new Date().toISOString() }], total: 1 } })
    if (path.endsWith('/configuration')) {
      const body = route.request().postDataJSON()
      saves.push(body)
      if (saves.length === 1) return route.fulfill({ status: 503, json: { message: '暂时无法保存，请重试。' } })
      station = { ...station, name: body.name, revision: 2, applied_revision: 2, sources: body.sources.map((source: VideoSource) => ({ ...source, has_password: true })) }
      return route.fulfill({ json: station })
    }
    return route.fulfill({ json: { items: [station], page: 1, page_size: 20, total: 1 } })
  })
  await page.goto('/stations')
  await expect(page.getByText('配置已应用', { exact: true })).toBeVisible()
  expect(previews).toBe(0)
  await page.getByRole('button', { name: '配置工位', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '配置工位' })
  await expect(dialog.getByRole('textbox', { name: '工位名称' })).toHaveValue(record.name)
  await expect(dialog.getByLabel('RTSP 密码', { exact: true })).toHaveValue('')
  await expect(dialog.getByLabel('RTSP 密码', { exact: true })).toHaveAttribute('placeholder', '已保存，留空保留原密码')
  await dialog.getByRole('textbox', { name: '工位名称' }).fill('一号制动阀装配工位')
  await dialog.getByLabel('预览帧率', { exact: true }).fill('30')
  await dialog.getByLabel('预览画面清晰度', { exact: true }).click()
  await page.getByText('2560 像素 · 2K', { exact: true }).click()
  await dialog.getByRole('button', { name: '保存配置' }).click()
  await expect(dialog.getByRole('alert')).toContainText('暂时无法保存')
  await dialog.getByRole('button', { name: '保存配置' }).click()
  await expect(dialog).toHaveCount(0)
  expect(saves[0].request_id).toBe(saves[1].request_id)
  expect(saves[1].sources[0].password).toBeNull()
  expect(saves[1].sources[0].preview_fps).toBe(30)
  expect(saves[1].sources[0].preview_width).toBe(2560)
  expect(saves[1].sources[0]).not.toHaveProperty('has_password')
  await page.getByRole('button', { name: '打开预览' }).click()
  await expect(page.getByRole('img', { name: `${camera.name}实时预览` })).toBeVisible()
  await page.setViewportSize({ width: 1440, height: 1000 })
  await page.screenshot({ path: 'var/verification/stations-workspace.png', fullPage: true })
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  await page.getByRole('button', { name: '停止预览' }).click()
  await expect(page.locator('.preview-screen').getByRole('img')).toHaveCount(0)
  const stoppedCount = previews
  await page.waitForTimeout(600)
  expect(previews).toBe(stoppedCount)
  await page.getByRole('button', { name: '配置历史' }).click()
  await expect(page.getByRole('dialog', { name: '配置历史' })).toContainText('版本 2')
  await page.keyboard.press('Escape')
  await page.getByRole('button', { name: '配置工位', exact: true }).click()
  await dialog.getByRole('button', { name: '添加视频源' }).click()
  await expect(dialog).toContainText('文件必须位于工位电脑上')
  await dialog.getByRole('textbox', { name: '视频源地址' }).fill('D:/Videos/test.mp4')
  await page.screenshot({ path: 'var/verification/stations-configuration.png', fullPage: true })
  await dialog.getByRole('button', { name: '移除视频源' }).click()
  await page.getByRole('button', { name: '确认', exact: true }).click()
  await expect(dialog.getByLabel('RTSP 账号', { exact: true })).toHaveValue('operator')
  await dialog.getByRole('button', { name: '清除密码' }).click()
  await dialog.getByRole('button', { name: '保存配置' }).click()
  await expect(dialog).toHaveCount(0)
  expect(saves.at(-1)?.sources[0].password).toBe('')
  expect(errors).toEqual([])
})

test('preview resumes after background pause but respects manual stop', async ({ page }) => {
  let previews = 0
  await page.route('**/api/stations**', route => {
    if (route.request().url().endsWith('/preview/video')) {
      return route.fulfill({ body: image, contentType: 'video/mp4', headers: { 'X-Frame-Sequence': String(++previews) } })
    }
    return route.fulfill({ json: { items: [record], page: 1, page_size: 20, total: 1 } })
  })
  const visibility = (hidden: boolean) => page.evaluate(value => {
    Object.defineProperty(document, 'hidden', { configurable: true, get: () => value })
    document.dispatchEvent(new Event('visibilitychange'))
  }, hidden)
  await page.goto('/stations')
  await page.getByRole('button', { name: '打开预览' }).click()
  await expect(page.locator('.preview-screen').getByRole('img')).toBeVisible()
  await expect(page.getByText('原视频 — × — · 预览 960 × 540')).toBeVisible()
  await visibility(true)
  await expect(page.locator('.preview-screen').getByRole('img')).toHaveCount(0)
  const paused = previews
  await page.waitForTimeout(400)
  expect(previews).toBe(paused)
  await visibility(false)
  await expect(page.locator('.preview-screen').getByRole('img')).toBeVisible()
  await page.getByRole('button', { name: '停止预览' }).click()
  await visibility(true)
  await visibility(false)
  await expect(page.getByRole('button', { name: '打开预览' })).toBeVisible()
  await expect(page.locator('.preview-screen').getByRole('img')).toHaveCount(0)
  const stopped = previews
  await page.waitForTimeout(400)
  expect(previews).toBe(stopped)
})

test('waiting frames, failures and offline station never keep a stale preview', async ({ page }) => {
  let station = structuredClone(record), phase = 'waiting', previews = 0
  await page.route('**/api/stations**', route => {
    if (route.request().url().endsWith('/preview/video')) {
      previews++
      if (phase === 'waiting') return route.fulfill({ status: 204 })
      if (phase === 'failure') return route.fulfill({ status: 503, json: { message: '视频连接中断' } })
      return route.fulfill({ body: image, contentType: 'video/mp4', headers: { 'X-Frame-Sequence': String(previews) } })
    }
    return route.fulfill({ json: { items: [station], page: 1, page_size: 20, total: 1 } })
  })
  await page.goto('/stations')
  await page.getByRole('button', { name: '打开预览' }).click()
  await expect(page.getByText('等待视频画面', { exact: true })).toBeVisible()
  phase = 'image'
  await expect(page.locator('.preview-screen').getByRole('img')).toBeVisible()
  phase = 'failure'
  await expect(page.getByText('视频连接中断', { exact: true })).toBeVisible()
  await expect(page.locator('.preview-screen').getByRole('img')).toHaveCount(0)
  phase = 'image'
  await expect(page.locator('.preview-screen').getByRole('img')).toBeVisible()
  station = { ...station, online: false, config_state: 'offline' }
  await page.getByRole('button', { name: '刷新', exact: true }).click()
  await expect(page.getByRole('button', { name: '打开预览' })).toBeDisabled()
  await expect(page.locator('.preview-screen').getByRole('img')).toHaveCount(0)
  const stoppedCount = previews
  await page.waitForTimeout(600)
  expect(previews).toBe(stoppedCount)
})

test('native video clears a stalled stream and cancels its reader', async ({ page }) => {
  await page.addInitScript(() => Reflect.set(window, 'stallPreview', true))
  await page.route('**/api/stations**', route => route.fulfill(route.request().url().endsWith('/preview/video')
    ? { body: image, contentType: 'video/mp4' }
    : { json: { items: [record], page: 1, page_size: 20, total: 1 } }))
  await page.goto('/stations')
  await page.getByRole('button', { name: '打开预览' }).click()
  await expect(page.locator('.preview-screen').getByRole('img')).toBeVisible()
  await expect(page.getByText('视频画面中断，正在重新连接。')).toBeVisible({ timeout: 7000 })
  await expect(page.locator('.preview-screen').getByRole('img')).toHaveCount(0)
  await expect.poll(() => page.evaluate(() => Reflect.get(window, 'previewCancelled'))).toBe(true)
  await page.getByRole('button', { name: '停止预览' }).click()
  await expect(page.locator('.preview-screen video')).not.toHaveAttribute('src')
})

test('rapid reopen does not let the previous player clean up the new one', async ({ page }) => {
  const errors: string[] = []
  page.on('pageerror', error => errors.push(error.message))
  await page.route('**/api/stations**', route => route.fulfill(route.request().url().endsWith('/preview/video')
    ? { body: image, contentType: 'video/mp4' }
    : { json: { items: [record], page: 1, page_size: 20, total: 1 } }))
  await page.goto('/stations')
  for (let i = 0; i < 3; i++) {
    await page.getByRole('button', { name: '打开预览' }).click()
    await expect(page.locator('.preview-screen').getByRole('img')).toBeVisible()
    await page.getByRole('button', { name: '停止预览' }).click()
  }
  await page.getByRole('button', { name: '打开预览' }).click()
  await expect(page.locator('.preview-screen').getByRole('img')).toBeVisible()
  await page.getByRole('button', { name: '停止预览' }).click()
  await expect(page.locator('.preview-screen video')).not.toHaveAttribute('src')
  expect(errors).toEqual([])
})

test('late video connection after stop never restores the image', async ({ page }) => {
  let release!: () => void
  const pending = new Promise<void>(resolve => { release = resolve })
  let requested = false
  const errors: string[] = []
  page.on('pageerror', error => errors.push(error.message))
  await page.route('**/api/stations**', async route => {
    if (route.request().url().endsWith('/preview/video')) {
      requested = true
      await pending
      return route.fulfill({ body: image, contentType: 'video/mp4' }).catch(() => {})
    }
    return route.fulfill({ json: { items: [record], page: 1, page_size: 20, total: 1 } })
  })
  await page.goto('/stations')
  await page.getByRole('button', { name: '打开预览' }).click()
  await expect.poll(() => requested).toBe(true)
  await page.getByRole('button', { name: '停止预览' }).click()
  release()
  await expect(page.locator('.preview-screen video')).not.toHaveAttribute('src')
  await expect(page.locator('.preview-screen').getByRole('img')).toHaveCount(0)
  expect(errors).toEqual([])
})

test('station empty state explains automatic registration', async ({ page }) => {
  await page.route('**/api/stations**', route => route.fulfill({ json: { items: [], total: 0, page: 1, page_size: 20 } }))
  await page.goto('/stations')
  await expect(page.getByText('连接第一台工位', { exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: '打开预览' })).toHaveCount(0)
})

test('field communication keeps edits during polling, retries safely and hides saved credentials', async ({ page }) => {
  let config = { enabled: false, host: '127.0.0.1', tcp_port: 18800, twin_enabled: false, twin_port: 18801, has_token: true, revision: 1, applied_revision: 1, protocol: 1, state: 'disabled', error: '', online: true }
  const saves: { request_id: string; token: string | null; host: string; enabled: boolean; twin_enabled: boolean }[] = []
  const errors: string[] = []
  page.on('pageerror', error => errors.push(error.message))
  await page.route('**/api/stations**', route => {
    if (new URL(route.request().url()).pathname.endsWith('/communication')) {
      if (route.request().method() === 'PUT') {
        const body = route.request().postDataJSON()
        saves.push(body)
        if (saves.length === 1) return route.fulfill({ status: 503, json: { message: '保存失败，请重试' } })
        config = { ...config, enabled: body.enabled, twin_enabled: body.twin_enabled, host: body.host, revision: config.revision + 1 }
      }
      return route.fulfill({ json: config })
    }
    return route.fulfill({ json: { items: [record], page: 1, page_size: 20, total: 1 } })
  })
  await page.goto('/stations')
  await page.getByRole('button', { name: '现场通信', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '现场通信' })
  await expect(dialog.getByLabel('现场通信凭据', { exact: true })).toHaveValue('')
  await dialog.getByRole('switch', { name: '启用现场通信', exact: true }).click()
  await dialog.getByRole('switch', { name: '数字孪生结果订阅' }).click()
  await dialog.getByLabel('工位监听地址', { exact: true }).fill('192.168.1.10')
  await page.waitForTimeout(2200)
  await expect(dialog.getByLabel('工位监听地址', { exact: true })).toHaveValue('192.168.1.10')
  await dialog.getByRole('button', { name: '保存通信配置' }).click()
  await expect(dialog.getByRole('alert')).toContainText('保存失败')
  await page.waitForTimeout(2200)
  await expect(dialog.getByRole('alert')).toContainText('保存失败')
  await dialog.getByRole('button', { name: '保存通信配置' }).click()
  await expect(dialog).toContainText('等待工位应用')
  expect(saves[0].request_id).toBe(saves[1].request_id)
  expect(saves[1].token).toBeNull()
  config = { ...config, state: 'listening', applied_revision: 2 }
  await expect(dialog).toContainText('端口已监听')
  await dialog.getByRole('button', { name: '生成新凭据' }).click()
  const token = await dialog.getByLabel('现场通信凭据', { exact: true }).inputValue()
  expect(token).toMatch(/^[a-f0-9]{48}$/)
  await dialog.getByRole('button', { name: '保存通信配置' }).click()
  await expect(dialog.getByLabel('现场通信凭据', { exact: true })).toHaveValue('')
  expect(saves[2].token).toBe(token)
  await page.setViewportSize({ width: 1440, height: 1000 })
  await page.screenshot({ path: 'var/verification/station-communication.png', fullPage: true })
  config = { ...config, revision: 4 }
  await expect(dialog).toContainText('配置已在其他页面更新')
  await expect(dialog.getByRole('button', { name: '保存通信配置' })).toBeDisabled()
  expect(errors).toEqual([])
})

test('live station receives browser configuration and relays decoded video', async ({ page, request }) => {
  test.skip(!process.env.IVISTEK_LIVE || !process.env.IVISTEK_TEST_STATION || !process.env.IVISTEK_TEST_VIDEO, 'Start an isolated station and provide a video on that computer')
  test.setTimeout(60000)
  const stationId = process.env.IVISTEK_TEST_STATION!
  const path = `/api/stations/${encodeURIComponent(stationId)}`
  const original: Station = await (await request.get(path)).json()
  const errors: string[] = []
  page.on('pageerror', error => errors.push(error.message))
  try {
    await page.goto('/stations')
    await page.locator('.station-item').filter({ hasText: original.name }).click()
    await page.getByRole('button', { name: '配置工位', exact: true }).click()
    const dialog = page.getByRole('dialog', { name: '配置工位' })
    await dialog.getByRole('button', { name: '添加视频源' }).click()
    await dialog.getByRole('textbox', { name: '视频源名称' }).fill('本机视频联调')
    await dialog.getByRole('textbox', { name: '视频源地址' }).fill(process.env.IVISTEK_TEST_VIDEO!)
    await dialog.getByRole('button', { name: '保存配置' }).click()
    await expect(dialog).toHaveCount(0)
    await page.locator('.source-tabs button').filter({ hasText: '本机视频联调' }).click()
    await expect(page.getByRole('button', { name: '打开预览' })).toBeEnabled({ timeout: 15000 })
    await page.getByRole('button', { name: '打开预览' }).click()
    const picture = page.getByRole('img', { name: '本机视频联调实时预览' })
    await expect(picture).toBeVisible({ timeout: 20000 })
    await expect.poll(() => picture.evaluate((video: HTMLVideoElement) => video.videoWidth)).toBeGreaterThan(0)
    // Keep viewing beyond a heartbeat cycle: status refresh must not stop the stream.
    await expect(page.locator('.source-tabs')).toContainText('正在采集', { timeout: 10000 })
    await expect(page.getByRole('button', { name: '停止预览' })).toBeVisible()
    await page.screenshot({ path: 'var/verification/stations-live.png', fullPage: true })
    await page.getByRole('button', { name: '停止预览' }).click()
    await expect(picture).toHaveCount(0)
    await expect.poll(async () => {
      const value: Station = await (await request.get(path)).json()
      return value.statuses.find(item => item.source_id === value.sources.find(source => source.name === '本机视频联调')?.id)?.state
    }, { timeout: 15000 }).toBe('idle')
    expect(errors).toEqual([])
  } finally {
    const latest: Station = await (await request.get(path)).json()
    const response = await request.put(`${path}/configuration`, { data: {
      name: original.name, enabled: original.enabled, revision: latest.revision, request_id: crypto.randomUUID(),
      sources: original.sources.map(source => ({ id: source.id, name: source.name, kind: source.kind, address: source.address, username: source.username,
        password: null, enabled: source.enabled, loop: source.loop, preview_fps: source.preview_fps, preview_width: source.preview_width })),
    } })
    expect(response.ok()).toBe(true)
  }
})
