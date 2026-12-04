import { expect, test, type Page, type Route } from '@playwright/test'
import type { StorageOverview, StorageResource } from '../src/features/system/useTrainingCleanup'

const tasks = ['首轮训练', '补充样本训练', '正在训练'].map((name, index) => ({
  id: String(index + 1).repeat(32),
  name,
  state: index === 2 ? 'running' : 'succeeded',
  project_id: 'a'.repeat(32),
  project_name: '装配质量检测',
  dataset_id: 'b'.repeat(32),
  dataset_name: '训练数据 V2',
}))
function fixture(): StorageOverview {
  const dataset = (index: number): StorageResource => ({
    source: 'trainer',
    kind: 'dataset',
    key: tasks[index].id,
    bytes: (index + 1) * 1024,
    complete: true,
    cleanable: index < 2,
    reason: index < 2 ? '已结束任务的可再生缓存' : '任务正在训练，保留图片副本',
    fingerprint: 'c'.repeat(64),
    tasks: [tasks[index]],
  })
  const blob: StorageResource = {
    ...dataset(0),
    kind: 'blob',
    key: 'd'.repeat(64),
    bytes: 4096,
    tasks: tasks.slice(0, 2),
  }
  return {
    items: [
      dataset(0),
      dataset(1),
      blob,
      { ...blob },
      { ...blob, source: 'platform', kind: 'package', key: 'b'.repeat(32), bytes: 3072 },
      dataset(2),
      ...tasks.flatMap((task, index) => [
        {
          ...dataset(index),
          kind: 'outputs',
          bytes: 1024 ** 3,
          cleanable: false,
          reason: '模型权重与结果保留',
          tasks: [task],
        },
        {
          ...dataset(index),
          kind: 'records',
          bytes: 4096,
          cleanable: false,
          reason: '任务参数与日志保留',
          tasks: [task],
        },
      ]),
    ],
    tasks,
    total: 11,
    page_size: 10,
    trainer_state: 'available',
  }
}
async function setup(
  page: Page,
  overview: () => StorageOverview,
  clean?: (route: Route) => Promise<void>,
) {
  await page.route('**/api/**', (route) => {
    const url = new URL(route.request().url())
    if (url.pathname === '/api/storage/training/clean') {
      if (!clean) throw new Error('预览不能提交清理请求')
      return clean(route)
    }
    if (url.pathname === '/api/storage/training') return route.fulfill({ json: overview() })
    if (url.pathname === '/api/storage')
      return route.fulfill({
        json: {
          nodes: [],
          measured_at: '2026-12-01T01:00:00Z',
          projects: [],
          transfers: [],
          purges: [],
          reclaimable_bytes: 0,
          reclaimable_images: 0,
          reclaimable_complete: true,
          evidence: { event_count: 0, used_bytes: 0, retention_days: 30, max_storage_mb: 256 },
        },
      })
    return route.fulfill({ status: 404, json: { message: '未匹配' } })
  })
  await open(page)
}
async function open(page: Page) {
  await page.goto('/system/storage')
  await page.getByRole('button', { name: '训练缓存', exact: true }).click()
  await expect(page.getByRole('heading', { name: '任务文件' })).toBeVisible()
}
async function selectAll(page: Page) {
  await page.getByRole('checkbox', { name: '选择本页全部可清理缓存' }).check()
  await page.getByRole('button', { name: '清理所选缓存', exact: true }).click()
  await expect(
    page.getByRole('dialog').getByRole('button', { name: '确认清理缓存', exact: true }),
  ).toBeEnabled()
}

test('shared resources count once, preview rechecks scope and cancel submits nothing', async ({
  page,
}) => {
  let data = fixture()
  await setup(page, () => data)
  await expect(page.locator('.task-card')).toHaveCount(3)
  await expect(page.locator('.shared-card')).toHaveCount(2)
  await expect(page.locator('.cache-overview')).toContainText('10.00 KiB')
  await expect(
    page.getByRole('checkbox', { name: '选择任务缓存 正在训练', exact: true }),
  ).toBeDisabled()
  await page.getByRole('checkbox', { name: '选择本页全部可清理缓存' }).check()
  await expect(page.getByRole('region', { name: '批量清理缓存' })).toContainText('已选 4 项')
  data = {
    ...data,
    items: data.items.map((item) =>
      item.kind === 'blob' ? { ...item, cleanable: false, reason: '新任务正在使用共用包' } : item,
    ),
  }
  await page.getByRole('button', { name: '清理所选缓存' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.locator('.operation-row')).toHaveCount(3)
  await expect(dialog).toContainText('1 项本次跳过')
  await expect(dialog).toContainText('新任务正在使用共用包')
  await expect(dialog.locator('.confirmation-summary')).toContainText('6.00 KiB')
  await dialog.getByRole('button', { name: '取消', exact: true }).click()
  await expect(dialog).toHaveCount(0)
})

test('batch resumes after reload with original request and no duplicate released bytes', async ({
  page,
}) => {
  const calls: Record<string, string>[] = []
  await setup(page, fixture, async (route) => {
    const payload = route.request().postDataJSON() as Record<string, string>
    calls.push(payload)
    if (calls.length === 2) return route.fulfill({ status: 503, json: { message: '暂时断线' } })
    return route.fulfill({
      json: {
        state: calls.length === 1 ? 'partial' : 'completed',
        released_bytes: 512,
        reason: calls.length === 1 ? '部分文件占用' : '清理完成',
      },
    })
  })
  await selectAll(page)
  await page.getByRole('dialog').getByRole('button', { name: '确认清理缓存', exact: true }).click()
  await expect(page.getByRole('dialog')).toContainText('已暂停后续清理')
  expect(calls).toHaveLength(2)
  await expect(page.getByRole('dialog')).toContainText('部分清理')
  // Model a browser closing while the second request was still awaiting its result.
  await page.evaluate(() => {
    const value = JSON.parse(sessionStorage.getItem('ivistek.training-cleanup.v1')!)
    value.operations[1].state = 'running'
    sessionStorage.setItem('ivistek.training-cleanup.v1', JSON.stringify(value))
  })
  await open(page)
  await expect(page.getByRole('button', { name: '继续上次清理' })).toBeVisible()
  expect(calls).toHaveLength(2)
  await page.getByRole('button', { name: '继续上次清理' }).click()
  await expect(page.getByRole('dialog')).toContainText('待确认')
  await page.getByRole('dialog').getByRole('button', { name: '继续清理未确认项' }).click()
  await expect(page.getByRole('dialog')).toContainText('已确认 4/4 项，累计确认释放 2.00 KiB')
  expect(calls).toHaveLength(5)
  expect(calls[2]).toEqual(calls[1])
  expect(calls.filter((call) => call.request_id === calls[0].request_id)).toHaveLength(1)
  expect(new Set(calls.map((call) => call.request_id)).size).toBe(4)
  expect(calls.every((call) => ['dataset', 'blob', 'package'].includes(call.kind))).toBe(true)
  await page.getByRole('dialog').getByRole('button', { name: '完成', exact: true }).click()
  await expect(page.getByRole('status')).toContainText('累计确认释放 2.00 KiB')
})

test('stop finishes only current operation and continue processes remaining items', async ({
  page,
}) => {
  let release: () => void = () => {}
  const held = new Promise<void>((resolve) => {
    release = resolve
  })
  let calls = 0
  await setup(page, fixture, async (route) => {
    calls++
    if (calls === 1) await held
    await route.fulfill({ json: { state: 'completed', released_bytes: 1024, reason: '已清理' } })
  })
  await selectAll(page)
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('button', { name: '确认清理缓存', exact: true }).click()
  await expect.poll(() => calls).toBe(1)
  await expect(dialog.getByRole('button', { name: '关闭弹窗' })).toBeDisabled()
  await dialog.getByRole('button', { name: '停止后续清理', exact: true }).click()
  release()
  await expect(dialog.getByRole('button', { name: '继续清理未确认项' })).toBeEnabled()
  expect(calls).toBe(1)
  await dialog.getByRole('button', { name: '继续清理未确认项' }).click()
  await expect(dialog).toContainText('已确认 4/4 项')
  expect(calls).toBe(4)
})

test('invalid results pause, definitive conflicts skip, malformed saved batches are ignored', async ({
  page,
}) => {
  await page.addInitScript(() => sessionStorage.setItem('ivistek.training-cleanup.v1', '{broken'))
  const calls: Record<string, string>[] = []
  await setup(page, fixture, async (route) => {
    calls.push(route.request().postDataJSON() as Record<string, string>)
    if (calls.length === 1)
      return route.fulfill({ json: { state: 'completed', released_bytes: -1 } })
    if (calls.length === 3)
      return route.fulfill({ status: 409, json: { message: '缓存已有新引用' } })
    await route.fulfill({ json: { state: 'completed', released_bytes: 1024, reason: '已清理' } })
  })
  await selectAll(page)
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('button', { name: '确认清理缓存', exact: true }).click()
  await expect(dialog).toContainText('清理结果不完整')
  expect(calls).toHaveLength(1)
  await dialog.getByRole('button', { name: '继续清理未确认项' }).click()
  await expect(dialog).toContainText('已确认 4/4 项，累计确认释放 3.00 KiB')
  await expect(dialog).toContainText('缓存已有新引用')
  expect(calls[1]).toEqual(calls[0])
})

test('filter and pagination reset selection; unknown statistics never show a zero total', async ({
  page,
}) => {
  const data = fixture()
  data.items = data.items.map((item) =>
    item.tasks[0]?.id === tasks[2].id ? { ...item, bytes: null, complete: false } : item,
  )
  await setup(page, () => data)
  await expect(
    page
      .locator('.task-card')
      .filter({ hasText: '正在训练' })
      .locator('.stat')
      .getByText('未知', { exact: true }),
  ).toHaveCount(2)
  await page.getByRole('checkbox', { name: '选择本页全部可清理缓存' }).check()
  await page.getByRole('button', { name: '可清理资源', exact: true }).click()
  await expect(page.getByRole('region', { name: '批量清理缓存' })).toHaveCount(0)
  await expect(page.locator('.task-card')).toHaveCount(2)
  await page.getByRole('checkbox', { name: '选择本页全部可清理缓存' }).check()
  await page.getByRole('button', { name: '下一页', exact: true }).click()
  await expect(page.getByText('共 11 个任务 · 第 2 页')).toBeVisible()
  await expect(page.getByRole('region', { name: '批量清理缓存' })).toHaveCount(0)
})

for (const mode of ['light', 'dark']) {
  test(`task summary, shared resources and batch preview layout (${mode})`, async ({ page }) => {
    await page.addInitScript(
      (mode) =>
        localStorage.setItem('ivistek.appearance.v1', JSON.stringify({ mode, accent: 'blue' })),
      mode,
    )
    await setup(page, fixture)
    for (const width of [1440, 1280]) {
      await page.setViewportSize({ width, height: 1000 })
      await expect
        .poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
        .toBe(true)
      await page.screenshot({
        path: `var/verification/training-batch-${mode}-${width}.png`,
        fullPage: true,
      })
    }
    await page.setViewportSize({ width: 1280, height: 900 })
    await selectAll(page)
    await page.screenshot({
      path: `var/verification/training-batch-preview-${mode}.png`,
      fullPage: true,
    })
    await page.getByRole('dialog').getByRole('button', { name: '取消', exact: true }).click()
  })
}
