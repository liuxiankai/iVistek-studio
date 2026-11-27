import { expect, test, type Page } from '@playwright/test'
import { createServer, type ServerResponse } from 'node:http'

const project = 'a'.repeat(32), thread = 'b'.repeat(32), action = 'c'.repeat(32), image = 'd'.repeat(32), turn = 'e'.repeat(32)
async function setup(page: Page) {
  const state = { messages: [] as Record<string, unknown>[], actionProject: project as string | null, confirms: 0, threads: false, sent: false, submitted: false, failure: false, cancelled: false, errors: [] as string[] }
  page.on('pageerror', e => state.errors.push(e.message))
  await page.route('**/api/**', async route => {
    const path = new URL(route.request().url()).pathname, method = route.request().method()
    if (path === `/api/projects/${project}`) return route.fulfill({ json: { id: project, name: '助手验收项目', task: 'detect', archived: false, description: '', image_count: 1, category_count: 1, created_at: '2026-11-26', updated_at: '2026-11-26' } })
    if (path.endsWith('/images')) return route.fulfill({ json: { items: [{ id: image, filename: 'part.png', width: 800, height: 600, annotation_state: 'unannotated' }], page: 1, page_size: 48, total: 1 } })
    if (path.endsWith('/thumbnail')) return route.fulfill({ contentType: 'image/svg+xml', body: '<svg xmlns="http://www.w3.org/2000/svg" width="80" height="60"><rect width="80" height="60" fill="gray"/></svg>' })
    if (path.endsWith('/imports') || path.endsWith('/categories')) return route.fulfill({ json: [] })
    if (path.endsWith('/assistant/threads')) {
      if (method === 'POST') { state.threads = true; return route.fulfill({ json: { id: thread } }) }
      return route.fulfill({ json: state.threads ? [{ id: thread, title: '查询和训练' }] : [] })
    }
    if (path.endsWith('/messages')) {
      state.messages.push(route.request().postDataJSON())
      if (state.failure) { state.failure = false; return route.fulfill({ status: 503, json: { message: '暂时无法提交，请重试' } }) }
      state.sent = true
      return route.fulfill({ json: { id: turn, state: 'queued' } })
    }
    if (path.endsWith('/decision')) { expect(route.request().postDataJSON()).toEqual({ decision: 'confirm' }); state.confirms++; state.submitted = true; return route.fulfill({ json: { id: action, tab: 'training' } }) }
    if (path.endsWith('/cancel-task')) { state.cancelled = true; return route.fulfill({ json: { state: 'cancel_requested' } }) }
    if (path.endsWith(`/threads/${thread}`)) return route.fulfill({ json: {
      id: thread,
      turns: state.sent ? [{ id: turn, input: { message: '使用960准备训练', selected_images: [image] }, state: 'succeeded', answer: '已准备训练参数，请确认。', error: '', trace: [{ title: '查询当前项目', state: 'read' }], usage: { prompt_tokens: 30, completion_tokens: 10 } }] : [],
      actions: state.sent ? [{ id: action, turn_id: turn, project_id: state.actionProject, tool: 'create_training', state: state.submitted ? 'submitted' : 'pending', error: '', preview: { title: '提交模型训练', project: '助手验收项目', dataset: '数据集 V1', parameters: { name: '训练 V2', preset: 'yolo26s.pt', epochs: 100, image_size: 960, batch: 8 }, report: { total: 100, excluded: 3, splits: { train: 80, val: 20, test: 0 }, warnings: [], categories: [{ name: 'part', train: 80, val: 20, test: 0 }] } }, result: state.submitted ? { id: action, tab: 'training' } : {}, progress: state.submitted ? { state: state.cancelled ? 'cancelled' : 'running', epoch: 5 } : undefined }] : [],
    } })
    if (path === '/api/system/assistant' || path === '/api/system/ai') return route.fulfill({ json: { revision: 0, enabled: false, base_url: '', model: '', has_key: false, daily_requests: 100, max_output_tokens: 4096 } })
    return route.fulfill({ json: { items: [], total: 0, page: 1, page_size: 20 } })
  })
  return state
}

test('floating assistant carries selected images, requires consent, retries exact messages and confirms only once', async ({ page }) => {
  const state = await setup(page)
  await page.goto(`/projects/${project}/images`)
  await page.getByRole('checkbox', { name: '选择图片 part.png' }).check()
  await page.getByRole('button', { name: '交给 AI 助手' }).click()
  await expect(page).toHaveURL(`/projects/${project}/images`)
  const panel = page.getByRole('region', { name: '全局 AI 助手' })
  await expect(panel).toBeVisible()
  await expect(panel.getByText('本次附带 1 张选中图片')).toBeVisible()
  await panel.getByPlaceholder('描述你希望完成的操作，Ctrl+Enter 发送').fill('使用960准备训练')
  await expect(panel.getByRole('button', { name: '发送', exact: true })).toBeDisabled()
  await panel.getByRole('checkbox').check()
  state.failure = true
  await panel.getByRole('button', { name: '发送', exact: true }).click()
  await expect(panel.getByText('暂时无法提交，请重试')).toBeVisible()
  await panel.getByRole('button', { name: '发送', exact: true }).click()
  await expect(panel.getByRole('button', { name: '确认执行' })).toBeVisible()
  expect(state.messages[0]).toEqual(state.messages[1])
  expect(state.messages[1]?.selected_images).toEqual([image])
  expect(state.messages[1]?.context_project_id).toBe(project)
  expect(state.confirms).toBe(0)
  await page.getByRole('button', { name: '全屏对话' }).click()
  await page.setViewportSize({ width: 1920, height: 1080 })
  await page.screenshot({ path: 'var/verification/assistant-confirmation.png', fullPage: true })
  await panel.getByRole('button', { name: '确认执行' }).click()
  await expect(panel.getByText('任务状态：处理中 · 第 5 轮')).toBeVisible()
  expect(state.confirms).toBe(1)
  await expect(panel.getByRole('link', { name: '查看任务结果' })).toHaveAttribute('href', `/projects/${project}/training?task=${action}`)
  await panel.getByRole('button', { name: '取消任务', exact: true }).click()
  await expect(panel.getByText('任务状态：已停止 · 第 5 轮')).toBeVisible()
  await expect(page).toHaveURL(`/projects/${project}/images`)
  await page.getByRole('button', { name: '收起 AI 助手' }).click()
  await page.reload()
  await page.getByRole('button', { name: '打开 AI 助手' }).click()
  await expect(page.getByRole('region', { name: '全局 AI 助手' })).toContainText('已提交')
  expect(state.errors).toEqual([])
})

test('one multimodal setting serves both workflows and does not expose a secret', async ({ page }) => {
  await setup(page)
  await page.goto('/system/settings?ai=assistant')
  await expect(page.getByRole('heading', { name: '多模态 AI 服务' })).toBeVisible()
  await expect(page.getByPlaceholder('密钥仅保存在服务端')).toHaveValue('')
  await expect(page.getByText('对话助手和辅助标注共用模型、密钥及每日额度。', { exact: false })).toBeVisible()
  await expect(page.getByRole('navigation', { name: 'AI 服务设置' })).toHaveCount(0)
})

test('global floating entry works without context and task links use their own project', async ({ page }) => {
  const state = await setup(page)
  state.actionProject = 'f'.repeat(32)
  await page.goto('/system/settings')
  await expect(page.getByRole('navigation', { name: '主导航', exact: true }).getByRole('link', { name: 'AI 助手' })).toHaveCount(0)
  await page.getByRole('button', { name: '打开 AI 助手' }).click()
  const panel = page.getByRole('region', { name: '全局 AI 助手' })
  await panel.getByRole('button', { name: '我们有哪些项目？' }).click()
  await panel.getByRole('checkbox').check()
  await panel.getByRole('button', { name: '发送', exact: true }).click()
  await expect(panel.getByRole('button', { name: '确认执行' })).toBeVisible()
  expect(state.messages[0]?.context_project_id).toBeNull()
  expect(state.messages[0]?.selected_images).toEqual([])
  await panel.getByRole('button', { name: '确认执行' }).click()
  await expect(panel.getByRole('link', { name: '查看任务结果' })).toHaveAttribute('href', `/projects/${state.actionProject}/training?task=${action}`)
  await page.reload()
  await page.getByRole('button', { name: '打开 AI 助手' }).click()
  await expect(panel.getByRole('link', { name: '查看任务结果' })).toHaveAttribute('href', `/projects/${state.actionProject}/training?task=${action}`)
  expect(state.errors).toEqual([])
})

test('legacy links redirect, context can be cleared, deleted project cannot execute', async ({ page }) => {
  const state = await setup(page)
  state.threads = state.sent = true
  state.actionProject = null
  await page.goto(`/projects/${project}/assistant?conversation=${thread}&images=${image}`)
  await expect(page).toHaveURL(new RegExp('/assistant\\?'))
  const panel = page.getByRole('region', { name: '全局 AI 助手' })
  await expect(panel.getByText('目标项目已删除，此操作不能继续执行。')).toBeVisible()
  await expect(panel.getByRole('button', { name: '确认执行' })).toHaveCount(0)
  await panel.getByRole('button', { name: '清除项目上下文' }).click()
  await expect(panel.getByText('本次附带 1 张选中图片')).toHaveCount(0)
  await expect(page).toHaveURL(`/assistant?conversation=${thread}`)
})

for (const tab of ['training', 'validation', 'datasets']) {
  test(`assistant result link opens the exact ${tab} record outside the first list page`, async ({ page }) => {
    const state = await setup(page)
    const report = { total: 10, objects: 10, empty_images: 0, excluded: 0, splits: { train: 8, val: 2, test: 0 }, warnings: [], errors: [], categories: [], tp: 0, fp: 0, fn: 0, precision: null, recall: null, f1: null }
    const target = { id: action, name: '历史目标记录', state: 'succeeded', epoch: 2, total: 2, completed: 2, error: '', log_tail: '', metrics: {}, options: { epochs: 2, image_size: 960, batch: 8, device: 'auto' }, context: { categories: [], warnings: [], model_name: '模型', dataset_name: '数据集', training_overlap: 0 }, report }
    const resource = tab === 'validation' ? 'validations' : tab
    await page.route(`**/api/projects/${project}/${resource}/${action}`, route => route.fulfill({ json: target }))
    await page.route(`**/api/projects/${project}/${resource}/${action}/images?*`, route => route.fulfill({ json: { items: [], total: 0, page: 1, page_size: 20 } }))
    await page.goto(`/projects/${project}/${tab}?${tab === 'datasets' ? 'version' : 'task'}=${action}`)
    await expect(page.getByRole('heading', { name: '历史目标记录', exact: false })).toBeVisible()
    await page.reload()
    await expect(page.getByRole('heading', { name: '历史目标记录', exact: false })).toBeVisible()
    expect(state.errors).toEqual([])
  })
}

test('Markdown supports tables and code, rejects active content, and desktop layouts stay within the viewport', async ({ page }) => {
  const state = await setup(page)
  state.threads = true
  const answer = '## 模型评估\n\n**建议补充困难样本**，优先检查漏检。\n\n| 类别 | 精确率 | 召回率 |\n| --- | --- | --- |\n| A03 | 0.92 | 0.76 |\n| A04 | 0.90 | 0.81 |\n\n### 下一步\n\n1. 审核标注\n2. 重新验证\n\n```python\nimage_size = 960\n```\n\n[查看说明](https://example.com/docs)\n\n<script>window.__unsafe = 1</script>\n<img src=x onerror="window.__unsafe=1">\n[危险链接](javascript:alert(1))\n![远程图片](https://example.invalid/tracker.png)'
  await page.route(`**/api/assistant/threads/${thread}`, route => route.fulfill({ json: { id: thread, turns: [{ id: turn, input: { message: '请分析 F8T03 项目的模型效果', selected_images: [] }, state: 'succeeded', answer, error: '', trace: [], usage: {} }], actions: [] } }))
  await page.goto(`/assistant?conversation=${thread}`)
  const markdown = page.locator('.assistant-markdown')
  await expect(markdown.getByRole('heading', { name: '模型评估' })).toBeVisible()
  await expect(markdown.locator('table tbody tr')).toHaveCount(2)
  await expect(markdown.locator('pre code')).toHaveText('image_size = 960\n')
  await expect(markdown.locator('strong')).toHaveText('建议补充困难样本')
  await expect(markdown.locator('img,script,iframe,a[href^="javascript:"]')).toHaveCount(0)
  await expect(markdown.getByRole('link', { name: '查看说明' })).toHaveAttribute('rel', 'noopener noreferrer')
  expect(await page.evaluate(() => '__unsafe' in window)).toBe(false)
  for (const [width, height] of [[1920, 1080], [2560, 1440]]) {
    await page.setViewportSize({ width, height })
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth && document.documentElement.scrollHeight <= innerHeight)).toBe(true)
    await page.locator('.assistant-messages').evaluate(el => { el.scrollTop = 0 })
    await page.screenshot({ path: `var/verification/assistant-markdown-${width}.png` })
  }
  await page.evaluate(() => localStorage.setItem('ivistek.appearance.v1', JSON.stringify({ mode: 'dark', accent: 'blue' })))
  await page.reload()
  await expect(markdown.getByRole('heading', { name: '模型评估' })).toBeVisible()
  await page.screenshot({ path: 'var/verification/assistant-markdown-dark.png' })
  expect(state.errors).toEqual([])
})

test('floating SSE survives resizing and reopening, reconnects without resending, and stop preserves partial text', async ({ page }) => {
  const state = await setup(page)
  state.threads = true
  const data = { id: thread, turns: [{ id: turn, input: { message: '分析模型', selected_images: [] }, state: 'running', answer: '', error: '', trace: [], usage: {} }], actions: [] }
  let output: ServerResponse | undefined
  let connections = 0
  const server = createServer((_req, res) => {
    output = res
    connections++
    res.writeHead(200, { 'Content-Type': 'text/event-stream', 'Access-Control-Allow-Origin': '*', 'Cache-Control': 'no-cache' })
    res.write(`event: snapshot\ndata: ${JSON.stringify(data)}\n\n`)
  })
  await new Promise<void>(resolve => server.listen(0, '127.0.0.1', resolve))
  const address = server.address()
  if (!address || typeof address === 'string') throw new Error('missing address')
  await page.route(`**/api/assistant/threads/${thread}`, route => route.fulfill({ json: data }))
  await page.route(`**/api/assistant/threads/${thread}/events`, route => route.fulfill({ status: 307, headers: { location: `http://127.0.0.1:${address.port}/stream` } }))
  await page.route(`**/api/assistant/threads/${thread}/stop`, route => {
    data.turns[0]!.state = 'cancelled'
    data.turns[0]!.error = '已停止本轮'
    return route.fulfill({ json: { state: 'cancelled' } })
  })
  try {
    await page.goto('/system/settings')
    await page.getByRole('button', { name: '打开 AI 助手' }).click()
    await expect.poll(() => connections).toBe(1)
    data.turns[0]!.answer = '## 初步分析\n\n**正在查询**'
    output!.write(`event: snapshot\ndata: ${JSON.stringify(data)}\n\n`)
    await expect(page.locator('.assistant-markdown h2')).toHaveText('初步分析')
    await page.getByRole('button', { name: '全屏对话' }).click()
    await expect(page.getByRole('dialog', { name: 'AI 助手对话窗口' }).getByRole('navigation', { name: '对话历史' })).toBeVisible()
    await page.getByRole('button', { name: '缩小对话窗口' }).click()
    expect(connections).toBe(1)
    await expect(page.getByRole('button', { name: '停止本轮' })).toBeVisible()
    await expect(page.getByRole('button', { name: '确认执行' })).toHaveCount(0)
    // Reading old text must not be disturbed by another chunk.
    data.turns[0]!.answer += '\n\n' + '历史分析内容\n\n'.repeat(70)
    output!.write(`event: snapshot\ndata: ${JSON.stringify(data)}\n\n`)
    const scroll = page.locator('.assistant-messages')
    await expect(scroll.getByText('历史分析内容', { exact: true })).toHaveCount(70)
    await scroll.evaluate(el => { el.scrollTop = 0; el.dispatchEvent(new Event('scroll')) })
    data.turns[0]!.answer += '\n新的结果'
    output!.write(`event: snapshot\ndata: ${JSON.stringify(data)}\n\n`)
    await expect(page.getByRole('button', { name: '回到最新回复' })).toBeVisible()
    await expect.poll(() => scroll.evaluate(el => el.scrollTop)).toBe(0)
    output!.destroy()
    await expect.poll(() => connections, { timeout: 10000 }).toBeGreaterThan(1)
    expect(state.messages).toHaveLength(0)
    await page.getByRole('button', { name: '收起 AI 助手' }).click()
    data.turns[0]!.answer += '\n收起窗口期间生成的文字'
    await page.getByRole('button', { name: '打开 AI 助手' }).click()
    await expect(page.locator('.assistant-markdown')).toContainText('收起窗口期间生成的文字')
    await page.getByRole('button', { name: '停止本轮' }).click()
    await expect(page.getByRole('button', { name: '停止本轮' })).toHaveCount(0)
    await expect(page.locator('.assistant-markdown')).toContainText('新的结果')
    await page.reload()
    await page.getByRole('button', { name: '打开 AI 助手' }).click()
    await expect(page.locator('.assistant-markdown')).toContainText('新的结果')
    expect(state.messages).toHaveLength(0)
    expect(state.errors).toEqual([])
  } finally {
    await page.goto('about:blank')
    server.closeAllConnections()
    await new Promise<void>(resolve => server.close(() => resolve()))
  }
})

test('empty workspace shows guidance and collapsible history', async ({ page }) => {
  await setup(page)
  await page.setViewportSize({ width: 1920, height: 1080 })
  await page.goto('/assistant')
  await expect(page.getByRole('heading', { name: '今天想完成什么？' })).toBeVisible()
  await page.screenshot({ path: 'var/verification/assistant-welcome.png' })
  await page.getByRole('button', { name: '收起对话历史' }).click()
  await expect(page.getByRole('navigation', { name: '对话历史' })).toHaveCount(0)
  await page.getByRole('button', { name: '展开对话历史' }).click()
  await expect(page.getByRole('navigation', { name: '对话历史' })).toBeVisible()
})

test('floating window preserves draft and conversation across size, close and navigation; compact history uses a selector', async ({ page }) => {
  const state = await setup(page)
  state.threads = true
  const other = '9'.repeat(32)
  await page.route('**/api/assistant/threads', route => route.fulfill({ json: [{ id: thread, title: '查询和训练' }, { id: other, title: '另一段对话' }] }))
  await page.route(`**/api/assistant/threads/${other}`, route => route.fulfill({ json: { id: other, turns: [], actions: [] } }))
  await page.setViewportSize({ width: 1920, height: 1080 })
  await page.goto('/system/settings')
  await page.getByRole('button', { name: '打开 AI 助手' }).click()
  const window = page.getByRole('dialog', { name: 'AI 助手对话窗口' })
  const input = window.getByPlaceholder('描述你希望完成的操作，Ctrl+Enter 发送')
  await expect(window.locator('.n-select')).toBeVisible()
  await expect(window.getByRole('navigation', { name: '对话历史' })).toHaveCount(0)
  await input.fill('这是一份尚未发送的草稿')
  await window.locator('.n-select').click()
  await page.locator('.n-base-select-option:visible').filter({ hasText: '另一段对话' }).click()
  await expect(window.locator('.n-select')).toContainText('另一段对话')
  await page.screenshot({ path: 'var/verification/assistant-floating.png' })
  await window.getByRole('button', { name: '全屏对话' }).click()
  await expect(window).toHaveAttribute('aria-modal', 'true')
  await expect(window.locator('.n-select')).toHaveCount(0)
  await expect(window.getByRole('navigation', { name: '对话历史' })).toBeVisible()
  await expect(window.getByRole('button', { name: '另一段对话' })).toHaveAttribute('aria-current', 'page')
  await expect(input).toHaveValue('这是一份尚未发送的草稿')
  await expect(page.locator('.layout')).toHaveAttribute('inert', '')
  await page.screenshot({ path: 'var/verification/assistant-floating-full.png' })
  await window.getByRole('button', { name: '缩小对话窗口' }).click()
  await expect(window.locator('.n-select')).toContainText('另一段对话')
  await expect(page.locator('.layout')).not.toHaveAttribute('inert')
  await window.getByRole('button', { name: '收起 AI 助手' }).click()
  await expect(window).not.toBeVisible()
  await page.getByRole('link', { name: '项目管理', exact: true }).click()
  await page.getByRole('button', { name: '打开 AI 助手' }).click()
  await expect(input).toHaveValue('这是一份尚未发送的草稿')
  await expect(window.locator('.n-select')).toContainText('另一段对话')
  await expect(page).toHaveURL('/projects')
  expect(state.messages).toHaveLength(0)
  expect(state.errors).toEqual([])
})

test('retry preserves original scope and draft, requires consent and reuses an ambiguous submission ID', async ({ page }) => {
  const state = await setup(page)
  state.threads = true
  const attempts: Record<string, unknown>[] = []
  await page.route(`**/api/assistant/threads/${thread}`, route => route.fulfill({ json: {
    id: thread, actions: [], turns: [{
      id: turn, input: { message: '查询原项目', context_project_id: project, selected_images: [image] },
      state: 'failed', answer: '未完成的回复', error: 'AI 服务繁忙', trace: [], usage: {},
    }],
  } }))
  await page.route(`**/api/assistant/threads/${thread}/messages`, route => {
    attempts.push(route.request().postDataJSON())
    return route.fulfill({ status: 503, json: { message: '提交结果暂时无法确认' } })
  })
  await page.goto('/system/settings')
  await page.getByRole('button', { name: '打开 AI 助手' }).click()
  const panel = page.getByRole('region', { name: '全局 AI 助手' })
  const retry = panel.getByRole('button', { name: '重试此消息' })
  await expect(retry).toBeDisabled()
  const input = panel.getByPlaceholder('描述你希望完成的操作，Ctrl+Enter 发送')
  await input.fill('保留这份新草稿')
  await panel.getByRole('checkbox').check()
  await retry.click()
  await expect(panel.getByText('提交结果暂时无法确认')).toBeVisible()
  await retry.click()
  await expect.poll(() => attempts.length).toBe(2)
  expect(attempts[0]).toEqual(attempts[1])
  expect(attempts[0]).toMatchObject({ message: '查询原项目', context_project_id: project, selected_images: [image], allow_project_context: true })
  expect(attempts[0]?.request_id).not.toBe(turn)
  await expect(input).toHaveValue('保留这份新草稿')
  expect(state.errors).toEqual([])
})
