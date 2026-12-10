import { controlLabel } from './fixtures/control-label'
import { expect, test, type Page } from '@playwright/test'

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
  await controlLabel(page.getByRole('checkbox', { name: '选择图片 part.png' })).check()
  await page.getByRole('button', { name: '交给 AI 助手' }).click()
  await expect(page).toHaveURL(`/projects/${project}/images`)
  const panel = page.getByRole('region', { name: '全局 AI 助手' })
  await expect(panel).toBeVisible()
  await expect(panel.getByText('本次附带 1 张选中图片')).toBeVisible()
  await panel.getByPlaceholder('描述你希望完成的操作，Ctrl+Enter 发送').fill('使用960准备训练')
  await expect(panel.getByRole('button', { name: '发送', exact: true })).toBeDisabled()
  await controlLabel(panel.getByRole('checkbox')).check()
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
  await expect(page.locator('.ant-layout-sider').getByRole('link', { name: 'AI 助手' })).toHaveCount(0)
  await page.getByRole('button', { name: '打开 AI 助手' }).click()
  const panel = page.getByRole('region', { name: '全局 AI 助手' })
  await panel.getByRole('button', { name: '我们有哪些项目？' }).click()
  await controlLabel(panel.getByRole('checkbox')).check()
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
  await controlLabel(panel.getByRole('checkbox')).check()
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
