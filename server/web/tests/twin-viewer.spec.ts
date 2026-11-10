import { readFileSync } from 'node:fs'
import { expect, test, type Page, type WebSocketRoute } from '@playwright/test'

const html = readFileSync(new URL('../../../station/examples/twin-viewer.html', import.meta.url), 'utf8')
const request = 'a'.repeat(32)
const ready = { version: 1, type: 'ready', station_id: 'station-01', readonly: true, capabilities: { images: true } }

async function setup(page: Page) {
  await page.route('**/twin-example', route => route.fulfill({ contentType: 'text/html', body: html }))
  const sockets: WebSocketRoute[] = []
  const commands: Record<string, unknown>[] = []
  await page.routeWebSocket('ws://127.0.0.1:18801/', ws => {
    sockets.push(ws)
    ws.onMessage(raw => {
      const command = JSON.parse(String(raw))
      commands.push(command)
      if (command.type === 'auth') ws.send(JSON.stringify(ready))
    })
  })
  await page.goto('/twin-example')
  const jpeg = await page.evaluate(() => {
    const canvas = document.createElement('canvas')
    canvas.width = 80; canvas.height = 60
    const context = canvas.getContext('2d')!
    context.fillStyle = '#117733'; context.fillRect(0, 0, 80, 60)
    return canvas.toDataURL('image/jpeg').split(',')[1]
  })
  const value = {
    version: 1, type: 'snapshot', request_id: request, session_id: 'session-01', station_id: 'station-01', product_id: 'TEST-001', plan_name: '外观检查',
    terminal: false, state: 'running', valid: true, image_requested: true, image_valid: true, image_remaining_ms: 7800,
    judgment: { scope: 'current', outcome: 'observed' }, categories: [{ id: 'part', name: 'part', description: '零件', color: '#3366ff' }],
    result: { session_id: 'session-01', station_id: 'station-01', sequence: 7, width: 80, height: 60, jpeg_base64: jpeg,
      detections: [{ category_id: 'part', x: 0.1, y: 0.2, width: 0.3, height: 0.4, confidence: 0.8 }], scene: { counts: { part: 1 } } },
  }
  await page.getByLabel('工位编号', { exact: true }).fill('station-01')
  await page.getByLabel('原检测请求 UUID').fill(request)
  await page.getByLabel('现场通信凭据').fill('test-memory-only-token')
  await page.getByRole('button', { name: '连接并订阅' }).click()
  await expect.poll(() => commands.filter(c => c.type === 'subscribe').length).toBe(1)
  return { sockets, commands, value }
}

async function alpha(page: Page) {
  return page.locator('canvas').evaluate((canvas: HTMLCanvasElement) => canvas.getContext('2d')!.getImageData(70, 50, 1, 1).data[3])
}

test('twin example draws paired JPEG, reconnects original request and clears at terminal', async ({ page }) => {
  const { sockets, commands, value } = await setup(page)
  sockets[0].send(JSON.stringify(value))
  await expect(page.locator('#state')).toContainText('实时画面 · 帧 7')
  await expect.poll(() => alpha(page)).toBe(255)
  await expect(page.locator('#counts')).toHaveText('零件：1')
  await expect(page.locator('#reply')).not.toContainText('jpeg_base64')
  expect(await page.evaluate(() => Object.values(localStorage).concat(Object.values(sessionStorage)))).toEqual([])
  sockets[0].close()
  await expect.poll(() => alpha(page)).toBe(0)
  await expect.poll(() => commands.filter(c => c.type === 'subscribe').length).toBe(2)
  expect(commands.filter(c => c.type === 'subscribe')).toEqual(Array(2).fill({ version: 1, type: 'subscribe', request_id: request, include_image: true }))
  expect(commands.some(c => c.type === 'start')).toBe(false)
  sockets[1].send(JSON.stringify(value))
  await expect(page.locator('#state')).toContainText('实时画面')
  sockets[1].send(JSON.stringify({ ...value, terminal: true, state: 'completed', image_valid: false, result: null, judgment: { scope: 'final', outcome: 'pass' } }))
  await expect(page.locator('#verdict')).toHaveText('本次最终判定：符合要求')
  await expect.poll(() => alpha(page)).toBe(0)
  await expect(page.locator('#state')).toContainText('本次检测已结束')
})

test('twin example expires frozen frames and rejects a mismatched session', async ({ page }) => {
  const { sockets, value } = await setup(page)
  sockets[0].send(JSON.stringify({ ...value, image_remaining_ms: 3000 }))
  await expect(page.locator('#state')).toContainText('实时画面')
  await expect(page.locator('#state')).toContainText('画面已过期')
  await expect.poll(() => alpha(page)).toBe(0)
  sockets[0].send(JSON.stringify({ ...value, session_id: 'other-session' }))
  await expect(page.locator('#state')).toContainText('回复或画面校验失败')
  await expect.poll(() => alpha(page)).toBe(0)
})

test('twin example ignores late image decoding after a stop', async ({ page }) => {
  const { sockets, value } = await setup(page)
  await page.evaluate(() => { HTMLImageElement.prototype.decode = () => new Promise(resolve => setTimeout(resolve, 700)) })
  sockets[0].send(JSON.stringify(value))
  await expect(page.locator('#identity')).toContainText('TEST-001')
  sockets[0].send(JSON.stringify({ ...value, state: 'stopped', terminal: true, valid: false, image_valid: false, result: null, judgment: { scope: 'none', outcome: 'unknown' } }))
  await expect(page.locator('#state')).toContainText('本次检测已结束')
  await page.waitForTimeout(800)
  await expect.poll(() => alpha(page)).toBe(0)
  await expect(page.locator('#verdict')).toHaveText('暂无有效判定')
})
