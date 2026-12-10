import { controlLabel } from './fixtures/control-label'
import { expect, test } from '@playwright/test'

const project = 'a'.repeat(32),
  image = 'b'.repeat(32)
const stamp = '2026-12-01T01:00:00Z'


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
  await controlLabel(page.getByRole('checkbox', { name: '选择回收站图片 样本.png' })).check()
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
