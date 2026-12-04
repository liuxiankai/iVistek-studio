import { expect, test, type Page } from '@playwright/test'

const project = 'a'.repeat(32),
  job = 'b'.repeat(32)
const task = {
  id: job,
  name: '首轮训练',
  state: 'succeeded',
  project_id: project,
  project_name: '装配项目',
  dataset_name: '数据集 V1',
}
const resource = {
  source: 'trainer',
  kind: 'dataset',
  key: job,
  bytes: 2048,
  complete: true,
  cleanable: true,
  reason: '已结束任务的可再生缓存，可清理',
  fingerprint: 'c'.repeat(64),
  tasks: [task],
}

async function mainOverview(page: Page) {
  await page.route('**/api/storage', (route) =>
    route.fulfill({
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
    }),
  )
}

test('training storage confirms scope, protects outputs and retries the original request', async ({
  page,
}) => {
  await mainOverview(page)
  let calls = 0,
    original: unknown,
    cleaned = false
  await page.route('**/api/storage/training?*', (route) =>
    route.fulfill({
      json: {
        items: [
          {
            ...resource,
            bytes: cleaned ? 0 : 2048,
            cleanable: !cleaned,
            reason: cleaned ? '文件不存在或已清理' : resource.reason,
          },
          {
            ...resource,
            kind: 'outputs',
            bytes: 3000,
            cleanable: false,
            reason: '模型权重及训练结果保留，不参与缓存清理',
          },
          {
            ...resource,
            kind: 'blob',
            key: 'd'.repeat(64),
            cleanable: false,
            reason: '数据包仍被排队或执行中的任务使用',
            tasks: [task, { ...task, id: 'e'.repeat(32), name: '第二轮', state: 'running' }],
          },
        ],
        total: 2,
        page_size: 10,
        trainer_state: 'available',
      },
    }),
  )
  await page.route('**/api/storage/training/clean', (route) => {
    calls++
    const payload = route.request().postDataJSON()
    if (calls === 1) {
      original = payload
      expect(payload).toMatchObject({
        source: 'trainer',
        kind: 'dataset',
        key: job,
        fingerprint: resource.fingerprint,
      })
      expect(payload.request_id).toMatch(/^[a-f0-9-]{36}$/)
      return route.fulfill({ status: 503, json: { message: '清理结果暂不可确认' } })
    }
    expect(payload).toEqual(original)
    cleaned = true
    return route.fulfill({
      json: { state: 'completed', released_bytes: 2048, reason: '已清理；需要时会重新生成或传输' },
    })
  })
  await page.goto('/system/storage')
  await page.getByRole('button', { name: '训练缓存', exact: true }).click()
  await expect(page.getByRole('heading', { name: '训练缓存' })).toBeVisible()
  await expect(page.getByRole('button', { name: '清理模型权重与训练结果 首轮训练' })).toHaveCount(0)
  await expect(page.getByRole('button', { name: '清理训练端共用数据包 首轮训练' })).toBeDisabled()
  await page.getByRole('button', { name: '清理任务缓存 首轮训练' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog).toContainText('2.00 KiB')
  await expect(dialog).toContainText('模型权重、训练结果和日志保留')
  await dialog.getByRole('button', { name: '取消', exact: true }).click()
  expect(calls).toBe(0)
  await page.getByRole('button', { name: '清理任务缓存 首轮训练' }).click()
  await dialog.getByRole('button', { name: '确认清理缓存' }).click()
  await expect(dialog).toContainText('清理结果暂不可确认')
  await dialog.getByRole('button', { name: '继续清理未确认项' }).click()
  await dialog.getByRole('button', { name: '完成', exact: true }).click()
  await expect(dialog).toHaveCount(0)
  await expect(page.getByText(/累计确认释放 2.00 KiB/)).toBeVisible()
  await expect(page.getByRole('button', { name: '清理任务缓存 首轮训练' })).toBeDisabled()
  await page.screenshot({ path: 'var/verification/training-storage.png', fullPage: true })
})

test('training storage clears stale permissions after outage and paginates', async ({ page }) => {
  await mainOverview(page)
  let outage = false
  await page.route('**/api/storage/training?*', (route) => {
    if (outage) return route.fulfill({ status: 503, json: { message: '统计暂不可用' } })
    const second = new URL(route.request().url()).searchParams.get('page') === '2'
    return route.fulfill({
      json: {
        items: second ? [] : [resource],
        total: 11,
        page_size: 10,
        trainer_state: second ? 'unknown' : 'available',
      },
    })
  })
  await page.goto('/system/storage')
  await page.getByRole('button', { name: '训练缓存', exact: true }).click()
  await page.getByRole('button', { name: '下一页', exact: true }).click()
  await expect(page.getByText('共 11 个任务 · 第 2 页')).toBeVisible()
  await expect(page.getByText(/训练端暂不可访问或尚不支持资源清理/)).toBeVisible()
  await page.getByRole('button', { name: '上一页', exact: true }).click()
  await expect(page.getByRole('button', { name: '清理任务缓存 首轮训练' })).toBeEnabled()
  outage = true
  await page.getByRole('button', { name: '刷新训练存储' }).click()
  await expect(page.getByText('统计暂不可用')).toBeVisible()
  await expect(page.getByRole('button', { name: '清理任务缓存 首轮训练' })).toHaveCount(0)
})
