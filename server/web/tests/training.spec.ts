import { expect, test } from '@playwright/test'
import { randomUUID } from 'node:crypto'
import type { TrainingTask } from '../src/features/training/api'

const projectId = '11111111111111111111111111111111'
const datasetId = '22222222222222222222222222222222'
const taskId = '33333333333333333333333333333333'
const project = {
  id: projectId,
  name: '阀体检测',
  description: '',
  task: 'detect',
  archived: false,
  image_count: 1000,
  category_count: 2,
  created_at: '2026-11-04T01:00:00Z',
  updated_at: '2026-11-04T01:00:00Z',
}
const version = { id: datasetId, name: 'V1 首批数据', report: { total: 1000 } }

test('create from dataset, retain idempotency key on retry, inspect progress, cancel and view models', async ({
  page,
}) => {
  let task: TrainingTask | null = null
  let requests = 0
  const requestIds: string[] = []
  let saved = false
  const errors: string[] = []
  page.on('pageerror', (error) => errors.push(error.message))
  await page.route('**/api/**', async (route) => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith('/training/environment'))
      return route.fulfill({
        json: {
          installed: true,
          reachable: true,
          engine_version: 'test',
          message: '训练引擎已安装',
        },
      })
    if (path === `/api/projects/${projectId}`) return route.fulfill({ json: project })
    if (path.endsWith('/datasets'))
      return route.fulfill({ json: { items: [version], total: 1, page: 1, page_size: 20 } })
    if (path.endsWith('/models'))
      return route.fulfill({
        json: {
          items: saved
            ? [
                {
                  id: taskId,
                  project_id: projectId,
                  dataset_id: datasetId,
                  name: 'V1 基线',
                  size_bytes: 5500000,
                  sha256: 'a'.repeat(64),
                  metrics: { 'metrics/mAP50(B)': 0.8 },
                  created_at: project.created_at,
                },
              ]
            : [],
          total: saved ? 1 : 0,
          page: 1,
          page_size: 20,
        },
      })
    if (path.endsWith('/download'))
      return route.fulfill({
        body: 'model',
        headers: {
          'Content-Type': 'application/octet-stream',
          'Content-Disposition': 'attachment; filename="best.pt"',
        },
      })
    if (path.endsWith('/cancel')) {
      task = { ...task!, cancel_requested: true, state: 'cancelled' }
      return route.fulfill({ json: task })
    }
    if (path.endsWith(`/training/${taskId}`)) return route.fulfill({ json: task })
    if (path.endsWith('/training')) {
      if (route.request().method() === 'POST') {
        const body = route.request().postDataJSON()
        requestIds.push(body.request_id)
        requests++
        if (requests === 1)
          return route.fulfill({ status: 503, json: { message: '连接短暂中断，请重试' } })
        task = {
          id: taskId,
          project_id: projectId,
          dataset_id: datasetId,
          base_model_id: null,
          name: body.name,
          state: 'running',
          epoch: 2,
          options: body,
          metrics: { 'metrics/mAP50(B)': 0.6 },
          error: '',
          log_tail: 'Epoch 2/10\n训练进行中',
          cancel_requested: false,
          created_at: project.created_at,
          updated_at: project.updated_at,
        }
        return route.fulfill({ status: 201, json: task })
      }
      return route.fulfill({
        json: { items: task ? [task] : [], total: task ? 1 : 0, page: 1, page_size: 20 },
      })
    }
    return route.fulfill({ status: 404, json: { message: '未匹配请求' } })
  })
  await page.goto(`/projects/${projectId}/training?dataset=${datasetId}`)
  const dialog = page.getByRole('dialog', { name: '创建训练任务' })
  await expect(dialog).toContainText('V1 首批数据')
  await expect(dialog).toContainText('YOLO26n')
  await dialog.getByRole('textbox', { name: '任务名称', exact: true }).fill('V1 基线')
  await dialog.getByRole('textbox', { name: '训练轮数', exact: true }).fill('10')
  await dialog.getByRole('textbox', { name: '任务名称', exact: true }).click()
  await dialog.getByRole('button', { name: '提交训练' }).click()
  await expect(dialog.getByRole('alert').filter({ hasText: '连接短暂中断' })).toBeVisible()
  await dialog.getByRole('button', { name: '提交训练' }).click()
  await expect(dialog).toHaveCount(0)
  expect(requestIds[0]).toBe(requestIds[1])
  expect(task!.options.preset).toBe('yolo26n.pt')
  expect(task!.options.workers).toBe(2)
  expect(task!.options.amp).toBe(true)
  expect(task!.options.image_cache).toBe('auto')
  await expect(page.locator('.training-detail')).toContainText('已完成 2 / 10 轮')
  await expect(page.locator('.training-log')).toContainText('Epoch 2/10')
  await page.getByRole('button', { name: '取消训练', exact: true }).click()
  await page.getByRole('button', { name: '确认取消训练' }).click()
  await expect(page.locator('.training-detail')).toContainText('已取消')
  await page.getByRole('button', { name: '重新创建训练', exact: true }).click()
  await expect(page.getByRole('dialog')).toContainText('不是接着上次轮次续跑')
  const retry = page.getByRole('dialog')
  await retry.getByText('训练性能设置', { exact: true }).click()
  await expect(retry.getByRole('textbox', { name: '数据加载进程', exact: true })).toHaveValue('2')
  await expect(retry.getByRole('switch', { name: '混合精度' })).toHaveAttribute(
    'aria-checked',
    'true',
  )
  await retry.getByRole('switch', { name: '混合精度' }).click()
  await retry.getByRole('textbox', { name: '数据加载进程', exact: true }).fill('0')
  await retry.getByRole('textbox', { name: '任务名称', exact: true }).click()
  await retry.getByRole('button', { name: '提交训练' }).click()
  await expect(retry).toHaveCount(0)
  expect(task!.options.workers).toBe(0)
  expect(task!.options.amp).toBe(false)
  expect(requestIds.at(-1)).not.toBe(requestIds[0])
  task = {
    ...task!,
    state: 'succeeded',
    cancel_requested: false,
    epoch: 10,
    metrics: { 'metrics/mAP50(B)': 0.8 },
    log_tail: '训练完成，best.pt 已校验保存。',
  }
  saved = true
  await page.getByRole('button', { name: '刷新', exact: true }).click()
  await expect(page.locator('.training-models')).toContainText('80.0%')
  const downloadPromise = page.waitForEvent('download')
  await page.getByRole('link', { name: '下载 best.pt' }).click()
  expect((await downloadPromise).suggestedFilename()).toBe('best.pt')
  await page.setViewportSize({ width: 1366, height: 900 })
  await page.evaluate(() => window.scrollTo(0, 0))
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  await page.screenshot({ path: 'var/verification/training-workspace.png', fullPage: true })
  expect(errors).toEqual([])
})

test('missing training engine keeps submission disabled and allows recheck', async ({ page }) => {
  let installed = false
  await page.route('**/api/**', (route) => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith('/training/environment'))
      return route.fulfill({
        json: { installed, reachable: true, engine_version: '', message: '尚未安装训练引擎' },
      })
    if (path === `/api/projects/${projectId}`) return route.fulfill({ json: project })
    return route.fulfill({
      json: {
        items: path.endsWith('/datasets') ? [version] : [],
        total: 0,
        page: 1,
        page_size: 20,
      },
    })
  })
  await page.goto(`/projects/${projectId}/training?dataset=${datasetId}`)
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('textbox', { name: '任务名称' }).fill('环境检查')
  await expect(dialog).toContainText('尚未安装训练引擎')
  await expect(dialog.getByRole('button', { name: '提交训练' })).toBeDisabled()
  installed = true
  await dialog.getByRole('button', { name: '重新检查' }).click()
  await expect(dialog.getByRole('button', { name: '提交训练' })).toBeEnabled()
})

test('training identifies uncovered classes and resets acknowledgement when changing dataset', async ({
  page,
}) => {
  const secondId = '44444444444444444444444444444444'
  const report = {
    total: 30,
    splits: { train: 20, val: 10, test: 0 },
    categories: [
      { id: 'a', name: 'part_a', description: '待补充零件', train: 0, val: 3 },
      { id: 'b', name: 'part_b', description: '稀少零件', train: 2, val: 0 },
    ],
  }
  let submitted = 0
  await page.route('**/api/**', async (route) => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith('/training/environment'))
      return route.fulfill({ json: { installed: true, reachable: true } })
    if (path === `/api/projects/${projectId}`) return route.fulfill({ json: project })
    if (path.endsWith('/datasets'))
      return route.fulfill({
        json: {
          items: [
            { ...version, report },
            { ...version, id: secondId, name: 'V2 补充样本', report },
          ],
          total: 2,
          page: 1,
          page_size: 20,
        },
      })
    if (path.endsWith('/training') && route.request().method() === 'POST') submitted++
    return route.fulfill({ json: { items: [], total: 0, page: 1, page_size: 20 } })
  })
  await page.goto(`/projects/${projectId}/training?dataset=${datasetId}`)
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('textbox', { name: '任务名称', exact: true }).fill('数据覆盖检查')
  await expect(dialog).toContainText('部分类别没有训练样本')
  await expect(dialog).toContainText('part_a · 待补充零件')
  await expect(dialog).toContainText('part_b（2 个）')
  await expect(dialog).toContainText('整体分数不能代表这些类别的效果')
  const submit = dialog.getByRole('button', { name: '提交训练' })
  await expect(submit).toBeDisabled()
  await dialog.getByRole('checkbox', { name: '本次暂不要求识别这些类别，继续训练' }).check()
  await expect(submit).toBeEnabled()
  await dialog.locator('.n-select').first().click()
  await page.getByText('V2 补充样本 · 30 张图片', { exact: true }).click()
  await expect(submit).toBeDisabled()
  await expect(dialog.getByRole('checkbox')).not.toBeChecked()
  expect(submitted).toBe(0)
})

test('live dataset to training submission and running task cancellation', async ({
  page,
  request,
}) => {
  test.skip(!process.env.IVISTEK_LIVE, 'Requires isolated live backend with training engine')
  test.setTimeout(90000)
  const project = await (
    await request.post('/api/projects', {
      data: { name: `训练流程验收 ${randomUUID().slice(0, 8)}` },
    })
  ).json()
  const base = `/api/projects/${project.id}`
  const category = await (
    await request.post(`${base}/categories`, { data: { name: 'valve', color: '#3468db' } })
  ).json()
  const batch = await (await request.post(`${base}/imports`, { data: { name: '训练样本' } })).json()
  await page.goto('/projects')
  for (let index = 0; index < 5; index++) {
    const bytes = await page.evaluate((index) => {
      const canvas = document.createElement('canvas')
      canvas.width = 64
      canvas.height = 64
      const context = canvas.getContext('2d')!
      context.fillStyle = `rgb(${index * 20},100,170)`
      context.fillRect(0, 0, 64, 64)
      return canvas.toDataURL('image/png').split(',')[1]!
    }, index)
    expect(
      (
        await request.put(
          `${base}/imports/${batch.id}/files/${randomUUID()}?filename=sample-${index}.png`,
          { data: Buffer.from(bytes, 'base64') },
        )
      ).ok(),
    ).toBe(true)
  }
  await request.post(`${base}/imports/${batch.id}/submit`)
  await expect.poll(async () => (await (await request.get(`${base}/images`)).json()).total).toBe(5)
  const images = (await (await request.get(`${base}/images`)).json()).items
  for (const image of images)
    await request.put(`${base}/images/${image.id}/annotation`, {
      data: {
        task: 'detect',
        revision: 0,
        mutation_id: randomUUID(),
        state: 'completed',
        objects: [
          {
            id: randomUUID(),
            category_id: category.id,
            kind: 'bbox',
            x: 0.25,
            y: 0.25,
            width: 0.5,
            height: 0.5,
          },
        ],
      },
    })
  const preview = await (await request.post(`${base}/datasets/preview`, { data: {} })).json()
  const version = await (
    await request.post(`${base}/datasets`, {
      data: { name: 'V1', request_id: randomUUID(), fingerprint: preview.fingerprint },
    })
  ).json()
  await page.goto(`/projects/${project.id}/datasets`)
  await page.getByRole('link', { name: '用于训练', exact: true }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('textbox', { name: '任务名称', exact: true }).fill('取消验收')
  await dialog.getByRole('button', { name: '提交训练' }).click()
  await expect(dialog).toHaveCount(0)
  const task = (await (await request.get(`${base}/training`)).json()).items[0]
  expect(task.dataset_id).toBe(version.id)
  await expect
    .poll(async () => (await (await request.get(`${base}/training/${task.id}`)).json()).state, {
      timeout: 30000,
    })
    .toBe('running')
  await page.getByRole('button', { name: '取消训练', exact: true }).click()
  await page.getByRole('button', { name: '确认取消训练' }).click()
  await expect(page.locator('.training-detail')).toContainText('已取消', { timeout: 30000 })
  expect((await (await request.get(`${base}/models`)).json()).total).toBe(0)
  expect((await request.delete(`${base}/datasets/${version.id}`)).status()).toBe(409)
})
