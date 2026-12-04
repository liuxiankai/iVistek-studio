import { expect, test } from '@playwright/test'

const project = 'a'.repeat(32),
  image = 'b'.repeat(32)
const stamp = '2026-12-01T01:00:00Z'

for (const mode of ['light', 'dark']) {
test(`recycle search, page selection, row actions and responsive layout (${mode})`, async ({ page }) => {
  await page.addInitScript(mode => localStorage.setItem('ivistek.appearance.v1', JSON.stringify({ mode, accent: 'blue' })), mode)
  let entries = [
    { id: '1'.repeat(32), filename: '装配工位_20261201_001.png', can_purge: true, references: [] },
    { id: '2'.repeat(32), filename: '装配工位_20261201_002.png', can_purge: false, references: [{ kind: 'dataset_version', id: 'v1', name: '首轮训练数据 V1' }] },
    { id: '3'.repeat(32), filename: '复核_边缘缺陷_003.png', can_purge: true, references: [] },
    { id: '4'.repeat(32), filename: '复核_光照变化_004.png', can_purge: true, references: [] },
  ].map((entry, index) => ({ ...entry, size_bytes: (index + 1) * 1240000, deleted_at: stamp }))
  let outage = false
  let requestedSize = ''
  await page.route('**/api/**', async route => {
    const url = new URL(route.request().url()), path = url.pathname
    if (path === `/api/projects/${project}`) return route.fulfill({ json: { id: project, name: '装配质量检测', archived: false, image_count: 486, category_count: 4, task: 'detect', updated_at: stamp } })
    if (path.endsWith('/thumbnail')) return route.fulfill({ contentType: 'image/svg+xml', body: '<svg xmlns="http://www.w3.org/2000/svg" width="180" height="136"><rect width="180" height="136" fill="#dee3e9"/><path d="M30 40h120v55H30z" fill="#82909f"/><circle cx="90" cy="68" r="27" fill="#526374"/><circle cx="90" cy="68" r="13" fill="#c7d1dc"/><path d="M40 32h100v70H40z" stroke="#16a085" stroke-width="2" fill="none"/></svg>' })
    if (path.endsWith('/recycle-bin')) {
      requestedSize = url.searchParams.get('page_size') ?? ''
      if (outage) return route.fulfill({ status: 503, json: { message: '回收站暂不可用' } })
      const filtered = entries.filter(entry => entry.filename.includes(url.searchParams.get('search') ?? '') && (url.searchParams.get('status') !== 'reclaimable' || entry.can_purge) && (url.searchParams.get('status') !== 'retained' || entry.references.length > 0) && (url.searchParams.get('status') !== 'blocked' || !entry.can_purge && !entry.references.length))
      return route.fulfill({ json: { items: filtered, total: filtered.length, page: 1, page_size: 48, summary: { images: entries.length, bytes: entries.reduce((sum, entry) => sum + entry.size_bytes, 0), reclaimable: entries.filter(entry => entry.can_purge).length, retained: entries.filter(entry => entry.references.length).length, blocked: 0 } } })
    }
    if (path.endsWith('/restore')) {
      const ids = route.request().postDataJSON().image_ids as string[]
      expect(ids).toEqual(['1'.repeat(32)])
      entries = entries.filter(entry => !ids.includes(entry.id))
      return route.fulfill({ json: { restored_ids: ids, skipped: [] } })
    }
    return route.fulfill({ status: 404, json: { message: '未匹配' } })
  })
  await page.goto(`/projects/${project}/recycle-bin`)
  await expect(page.getByRole('button', { name: '永久删除图片 装配工位_20261201_002.png' })).toBeDisabled()
  await page.getByRole('button', { name: '历史引用保留', exact: true }).click()
  await expect(page.getByRole('checkbox', { name: /^选择回收站图片/ })).toHaveCount(1)
  await page.getByRole('button', { name: '全部图片', exact: true }).click()
  await page.getByRole('checkbox', { name: '全选当前页' }).check()
  await expect(page.getByRole('region', { name: '已选图片操作' })).toContainText('已选 4 张')
  await page.screenshot({ path: `var/verification/recycle-${mode}.png`, fullPage: true })
  await page.getByRole('button', { name: '取消选择' }).click()
  await expect(page.getByRole('region', { name: '已选图片操作' })).toHaveCount(0)
  await page.getByRole('textbox', { name: '搜索回收站图片' }).fill('复核')
  await page.getByRole('button', { name: '搜索', exact: true }).click()
  await expect(page.getByRole('checkbox', { name: /^选择回收站图片/ })).toHaveCount(2)
  await page.locator('.pagination-size').click()
  await page.locator('.n-base-select-option:visible').filter({ hasText: '12 条/页' }).click()
  await expect.poll(() => requestedSize).toBe('12')
  await page.getByRole('textbox', { name: '搜索回收站图片' }).fill('')
  await page.getByRole('button', { name: '搜索', exact: true }).click()
  await page.getByRole('button', { name: '可清理', exact: true }).click()
  await expect(page.getByRole('checkbox', { name: /^选择回收站图片/ })).toHaveCount(3)
  await page.getByRole('button', { name: '恢复图片 装配工位_20261201_001.png', exact: true }).click()
  await expect(page.getByText('已恢复 1 张图片。')).toBeVisible()
  await expect(page.getByRole('checkbox', { name: /^选择回收站图片/ })).toHaveCount(2)
  await page.setViewportSize({ width: 768, height: 900 })
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  await page.screenshot({ path: `var/verification/recycle-narrow-${mode}.png`, fullPage: true })
  outage = true
  await page.getByRole('checkbox', { name: '全选当前页' }).check()
  await page.getByRole('button', { name: '刷新', exact: true }).click()
  await expect(page.getByText('回收站暂不可用')).toBeVisible()
  await expect(page.getByRole('heading', { name: '回收站是空的' })).toHaveCount(0)
  await expect(page.getByRole('region', { name: '已选图片操作' })).toHaveCount(0)
})
}

test('recycle bin preserves reference explanation and restores selected images', async ({
  page,
}) => {
  let restored = false
  await page.route('**/api/**', async (route) => {
    const path = new URL(route.request().url()).pathname
    if (path === `/api/projects/${project}`)
      return route.fulfill({
        json: {
          id: project,
          name: '存储验收项目',
          archived: false,
          image_count: 0,
          category_count: 1,
          task: 'detect',
          updated_at: stamp,
        },
      })
    if (path.endsWith('/thumbnail'))
      return route.fulfill({
        contentType: 'image/svg+xml',
        body: '<svg xmlns="http://www.w3.org/2000/svg" width="64" height="48"><rect width="64" height="48" fill="#bacade"/></svg>',
      })
    if (path.endsWith('/recycle-bin'))
      return route.fulfill({
        json: {
          total: restored ? 0 : 1,
          items: restored
            ? []
            : [
                {
                  id: image,
                  filename: '样本.png',
                  size_bytes: 1234,
                  deleted_at: stamp,
                  references: [{ kind: 'dataset_version', id: 'v1', name: '基准 V1' }],
                },
              ],
          page: 1,
          page_size: 48,
        },
      })
    if (path.endsWith('/purge-preview')) return route.fulfill({ json: { selected_count: 1, eligible_ids: [], retained_count: 1, blocked_count: 0, estimated_bytes: 0, estimate_complete: true, skipped: [{ id: image, filename: '样本.png', reason: '数据集「基准 V1」仍在使用原图' }] } })
    if (path.endsWith('/restore')) {
      expect(route.request().postDataJSON()).toEqual({ image_ids: [image] })
      restored = true
      return route.fulfill({ json: { restored_ids: [image], skipped: [] } })
    }
    return route.fulfill({ status: 404, json: { message: '未匹配' } })
  })
  await page.goto(`/projects/${project}/recycle-bin`)
  await expect(page.getByText('数据集：基准 V1')).toBeVisible()
  await expect(page.getByRole('heading', { name: '项目信息', exact: true })).toHaveCount(0)
  await page.getByRole('checkbox', { name: '选择回收站图片 样本.png' }).check()
  await page.getByRole('button', { name: '永久删除所选图片' }).click()
  const dialog = page.getByRole('dialog', { name: '永久删除图片' })
  await expect(dialog).toContainText('所选图片当前均不能永久删除')
  await expect(dialog.getByRole('button', { name: '确认永久删除' })).toBeDisabled()
  await dialog.getByRole('button', { name: '取消', exact: true }).click()
  await page.getByRole('button', { name: '恢复所选图片' }).click()
  await expect(page.getByText('已恢复 1 张图片。')).toBeVisible()
  await expect(page.getByRole('checkbox', { name: '选择回收站图片 样本.png' })).toHaveCount(0)
})

test('storage shows unavailable nodes, file accounting and confirmed cleanup', async ({ page }) => {
  let cleaned = false
  await page.route('**/api/**', async (route) => {
    const path = new URL(route.request().url()).pathname
    if (path === '/api/storage/training') return route.fulfill({ json: { items: [], total: 0, page_size: 10, trainer_state: 'available' } })
    if (path === '/api/storage')
      return route.fulfill({
        json: {
          measured_at: stamp,
          reclaimable_bytes: 2000,
          reclaimable_images: 1,
          reclaimable_complete: true,
          nodes: [
            {
              role: 'platform',
              service_id: 'platform',
              state: 'available',
              directory: 'D:/data/platform',
              complete: true,
              total_bytes: 1234000,
              disk_free_bytes: 50000000,
              measured_at: stamp,
              buckets: [{ path: 'images/originals', files: 20, bytes: 1234000 }],
            },
            { role: 'trainer', service_id: 'trainer', state: 'unknown' },
          ],
          projects: [
            {
              id: project,
              name: '存储验收项目',
              archived: false,
              images: 20,
              trashed: 1,
              original_bytes: 1234000,
              datasets: 2,
              models: 1,
              model_bytes: 12000000,
            },
          ],
          evidence: { event_count: 0, used_bytes: 0, retention_days: 30, max_storage_mb: 256 },
          purges: [],
          transfers: [
            {
              id: 'c'.repeat(32),
              name: '存储验收项目',
              direction: 'export',
              state: cleaned ? 'expired' : 'succeeded',
              bytes: cleaned ? 0 : 2000,
              exists: !cleaned,
              expired: !cleaned,
              expires_at: stamp,
            },
          ],
        },
      })
    if (path.endsWith('/clean-expired-exports')) {
      expect(route.request().postDataJSON()).toEqual({ transfer_ids: ['c'.repeat(32)] })
      cleaned = true
      return route.fulfill({ json: { results: [{ released_bytes: 2000, reason: '已清理' }] } })
    }
    return route.fulfill({ status: 404, json: { message: '未匹配' } })
  })
  await page.goto('/system/storage')
  await expect(page.getByRole('heading', { name: '存储管理', exact: true })).toBeVisible()
  await expect(page.getByText('该服务暂不可访问或尚不支持存储统计，占用未知。')).toBeVisible()
  await expect(page.getByText('原始图片', { exact: true })).toBeVisible()
  await page.screenshot({ path: 'var/verification/storage-overview.png', fullPage: true })
  await expect(page.getByText('D:/data/platform')).not.toBeVisible()
  await page.getByText('查看目录明细').click()
  await expect(page.getByText('D:/data/platform')).toBeVisible()
  await page.getByRole('button', { name: '导入导出', exact: true }).click()
  await page.getByRole('button', { name: '清理列表中过期导出包' }).click()
  await page.getByRole('dialog').getByRole('button', { name: '确认清理', exact: true }).click()
  await expect(page.getByText(/本次释放/)).toBeVisible()
  await expect(page.getByRole('button', { name: '清理列表中过期导出包' })).toBeDisabled()
})
