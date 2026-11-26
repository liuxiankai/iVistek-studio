import { expect, test } from '@playwright/test'
import type { DiagnosticJob, DiagnosticSnapshot, FieldCommand } from '../src/features/stations/diagnostics'

const station = { id: 'station-01', name: '装配工位', hostname: 'ASSEMBLY-01', os: 'Windows', enabled: true, online: true, last_seen: Date.now() / 1000, revision: 1, applied_revision: 1, config_state: 'applied', config_error: '', sources: [], statuses: [] }
const initial: DiagnosticSnapshot = {
  communication: { state: 'listening', error: '', revision: 1, applied_revision: 1, config_error: '' },
  online: true, diagnostic_protocol: 1, last_seen: Date.now() / 1000,
  metrics: { controller_clients: 1, twin_clients: 2, last_command: '', last_request_id: null, last_command_at: 0, last_elapsed_ms: 0, last_reply_code: 0, last_delivery_at: 0 },
  applications: [{ id: 'app-01', name: '制动阀错漏装', external_code: 'VALVE_A', revision: 1 }],
  jobs: [], captures: [], detection: null,
}

test('commissioning preserves request on retry, shows receipt, scopes stop and clears stale metrics', async ({ page }) => {
  let snapshot = structuredClone(initial)
  const submissions: { request_id: string; transport: 'controller' | 'twin'; command: FieldCommand }[] = []
  const errors: string[] = []
  page.on('pageerror', error => errors.push(error.message))
  await page.route('**/api/stations**', route => {
    if (new URL(route.request().url()).pathname.endsWith('/diagnostics')) {
      if (route.request().method() === 'POST') {
        const body = route.request().postDataJSON()
        submissions.push(body)
        if (submissions.length === 1) return route.fulfill({ status: 503, json: { message: '暂时无法提交，请沿用原请求重试' } })
        const job: DiagnosticJob = { id: body.request_id, state: 'pending', transport: body.transport, command: body.command, reply: {}, error: '', elapsed_ms: 0, created_at: Date.now() / 1000, expires_at: Date.now() / 1000 + 20 }
        snapshot.jobs.unshift(job)
        return route.fulfill({ status: 202, json: job })
      }
      return route.fulfill({ json: snapshot })
    }
    return route.fulfill({ json: { items: [station], total: 1 } })
  })
  await page.goto('/stations')
  await page.getByRole('button', { name: '联调与诊断', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '现场联调与诊断' })
  await expect(dialog.getByRole('button', { name: '发送启动' })).toBeDisabled()
  await dialog.getByRole('button', { name: '新建检测请求' }).click()
  await dialog.getByLabel('联调产品编号').fill('TEST001')
  const requestId = await dialog.getByLabel('检测请求编号', { exact: true }).inputValue()
  await dialog.getByRole('button', { name: '发送启动' }).click()
  await expect(dialog.getByText('暂时无法提交，请沿用原请求重试', { exact: true })).toBeVisible()
  await dialog.getByRole('button', { name: '发送启动' }).click()
  await expect(dialog).toContainText('正在等待工位回执')
  await expect(dialog.getByRole('button', { name: '停止原请求' })).toBeDisabled()
  expect(submissions[0].request_id).toBe(submissions[1].request_id)
  expect(submissions[1].command.request_id).toBe(requestId)
  expect(submissions[1].command.code).toBe('VALVE_A')
  snapshot.jobs[0] = { ...snapshot.jobs[0], state: 'succeeded', elapsed_ms: 52, reply: { type: 'snapshot', state: 'loading', valid: false, request_id: requestId, product_id: 'TEST001', session_id: 'session-01' } }
  await expect(dialog.getByText('收到回执', { exact: true })).toBeVisible()
  await expect(dialog).toContainText('本次回执暂无有效检测结果')
  await dialog.getByRole('button', { name: '停止原请求' }).click()
  await expect.poll(() => submissions.length).toBe(3)
  expect(submissions[2].command).toEqual({ version: 1, type: 'stop', request_id: requestId })
  snapshot.jobs[0] = { ...snapshot.jobs[0], state: 'succeeded', elapsed_ms: 30, reply: { type: 'snapshot', state: 'stopped', valid: false, request_id: requestId } }
  await expect(dialog).toContainText('已停止')
  await dialog.getByLabel('通信通道', { exact: true }).click()
  await page.getByText('数字孪生 WebSocket（只读）', { exact: true }).last().click()
  await expect(dialog.getByRole('button', { name: '发送启动' })).toHaveCount(0)
  await dialog.getByRole('switch', { name: '验证画面接收' }).click()
  await dialog.getByRole('button', { name: '验证订阅', exact: true }).click()
  await expect.poll(() => submissions.length).toBe(4)
  expect(submissions[3].transport).toBe('twin')
  expect(submissions[3].command.request_id).toBe(requestId)
  expect(submissions[3].command.include_image).toBe(true)
  snapshot.jobs[0] = { ...snapshot.jobs[0], state: 'succeeded', reply: { type: 'snapshot', image_requested: true, image_valid: true, image_receipt: { received: true, bytes: 1420, sequence: 7 } } }
  await expect(dialog).toContainText('已通过工位 WebSocket 接收并解码画面：帧 7，1420 字节')
  await dialog.getByRole('button', { name: '验证订阅', exact: true }).click()
  await expect.poll(() => submissions.length).toBe(5)
  snapshot.jobs[0] = { ...snapshot.jobs[0], state: 'failed', error: '联调指令已过期，请查询原请求。' }
  await expect(dialog).toContainText('联调指令已过期')
  await page.setViewportSize({ width: 1440, height: 1000 })
  await dialog.locator('.diagnostic-body').evaluate(element => { element.scrollTop = 0 })
  await dialog.getByText('装配工位', { exact: true }).click()
  await page.screenshot({ path: 'var/verification/station-diagnostics.png', fullPage: true })
  await dialog.getByRole('button', { name: '关闭', exact: true }).click()
  await page.getByRole('button', { name: '联调与诊断', exact: true }).click()
  await expect(dialog.getByLabel('检测请求编号', { exact: true })).toHaveValue(requestId)
  snapshot = { ...snapshot, online: false, metrics: null }
  await expect(dialog.getByText('工位未连接', { exact: true })).toBeVisible()
  await expect(dialog.locator('.diagnostic-card').first()).toContainText('状态未知')
  await expect(dialog.getByRole('button', { name: '查询原请求' })).toBeDisabled()
  expect(errors).toEqual([])
})

test('diagnostics recover from initial fetch failure without claiming a connection', async ({ page }) => {
  let failed = true
  await page.route('**/api/stations**', route => {
    if (route.request().url().endsWith('/diagnostics')) return failed ? route.fulfill({ status: 503, json: { message: '诊断连接中断' } }) : route.fulfill({ json: initial })
    return route.fulfill({ json: { items: [station], total: 1 } })
  })
  await page.goto('/stations')
  await page.getByRole('button', { name: '联调与诊断' }).click()
  const dialog = page.getByRole('dialog', { name: '现场联调与诊断' })
  await expect(dialog).toContainText('状态读取失败')
  await expect(dialog.getByRole('button', { name: '查询原请求' })).toBeDisabled()
  failed = false
  await expect(dialog).toContainText('工位在线')
  await expect(dialog.locator('.diagnostic-card').first()).toContainText('1 个')
})

test('persistent commissioning routes saved plans, shows received messages and disconnects without stopping', async ({ page }) => {
  const snapshot: DiagnosticSnapshot = structuredClone(initial)
  snapshot.diagnostic_protocol = 2
  snapshot.live = { state: 'disconnected' }
  snapshot.applications[0].plans = [
    { id: 'one', name: '外观方案', inspection_item: 'appearance', match: { variant: 'A' }, model_name: '外观模型', source_name: '工位相机' },
    { id: 'two', name: '包装方案', inspection_item: 'package', match: {}, model_name: '包装模型', source_name: '包装相机' },
  ]
  const actions: string[] = [], commands: { connection_id: string; command: FieldCommand }[] = []
  await page.route('**/api/stations**', route => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith('/diagnostics/connection')) {
      const body = route.request().postDataJSON()
      actions.push(body.action)
      snapshot.live = { ...snapshot.live, connection_id: body.connection_id, transport: body.transport,
        state: body.action === 'disconnect' ? 'disconnected' : 'connected', fresh: body.action !== 'disconnect',
        reported_at: Date.now() / 1000 }
      return route.fulfill({ json: snapshot.live })
    }
    if (path.endsWith('/diagnostics')) {
      if (route.request().method() === 'POST') {
        const body = route.request().postDataJSON()
        commands.push(body)
        const job: DiagnosticJob = { id: body.request_id, state: 'succeeded', transport: body.transport,
          command: body.command, reply: { type: 'snapshot', state: 'loading', request_id: body.command.request_id },
          error: '', elapsed_ms: 12, created_at: Date.now() / 1000, expires_at: Date.now() / 1000 + 20 }
        snapshot.jobs.unshift(job)
        return route.fulfill({ status: 202, json: job })
      }
      return route.fulfill({ json: snapshot })
    }
    return route.fulfill({ json: { items: [station], total: 1 } })
  })
  await page.goto('/stations')
  await page.getByRole('button', { name: '联调与诊断', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '现场联调与诊断' })
  await expect(dialog).toContainText('外观模型')
  await dialog.getByRole('button', { name: '新建检测请求' }).click()
  await dialog.getByLabel('联调产品编号').fill('SN-01')
  await expect(dialog.getByRole('button', { name: '发送启动' })).toBeDisabled()
  await dialog.getByRole('button', { name: '建立联调连接' }).click()
  await expect(dialog).toContainText('模拟连接已建立')
  await dialog.getByRole('button', { name: '发送启动' }).click()
  await expect.poll(() => commands.length).toBe(1)
  expect(commands[0].command.inspection_item).toBe('appearance')
  expect(commands[0].command.attributes).toEqual({ variant: 'A' })
  expect(commands[0].connection_id).toBe(snapshot.live?.connection_id)
  const requestId = commands[0].command.request_id.replaceAll('-', '')
  snapshot.live = { ...snapshot.live!, request_id: requestId, received: 3, sent: 1, last_received_at: Date.now() / 1000,
    reply: { type: 'snapshot', request_id: requestId, product_id: 'SN-01', plan_name: '外观方案', state: 'running', valid: false },
    events: [1, 2, 3].map(sequence => ({ sequence, at: Date.now() / 1000, direction: 'received', kind: 'snapshot', request_id: requestId, payload: JSON.stringify({ sequence }), truncated: false })) }
  const feedback = dialog.getByLabel('联调连接实际反馈')
  await expect(feedback).toContainText('SN-01')
  await expect(feedback.getByLabel('连续收发记录').locator('details')).toHaveCount(3)
  await feedback.getByRole('button', { name: '暂停自动滚动' }).click()
  snapshot.live.events!.push({ sequence: 4, at: Date.now() / 1000, direction: 'received', kind: 'snapshot', request_id: requestId, payload: '{}', truncated: false })
  await expect(feedback.getByLabel('连续收发记录').locator('details')).toHaveCount(4)
  await page.setViewportSize({ width: 1920, height: 1080 })
  await page.screenshot({ path: 'var/verification/station-live-diagnostics.png', fullPage: true })
  await dialog.getByRole('button', { name: '断开联调连接' }).click()
  await expect(dialog).toContainText('模拟连接未建立')
  await expect(dialog.getByRole('button', { name: '停止原请求' })).toBeDisabled()
  expect(commands.map(item => item.command.type)).toEqual(['start'])
  expect(actions).toContain('disconnect')
  await dialog.getByRole('button', { name: '建立联调连接' }).click()
  await dialog.getByRole('button', { name: '关闭', exact: true }).click()
  await expect.poll(() => actions.filter(action => action === 'disconnect').length).toBe(2)
})
