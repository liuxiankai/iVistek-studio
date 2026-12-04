import { expect, test } from '@playwright/test'

const project = 'a'.repeat(32), free = '1'.repeat(32), retained = '2'.repeat(32), occupied = '3'.repeat(32)
const stamp = '2026-12-01T01:00:00Z'

test('purge checks exact selection, fails closed and never expands deletion after preview', async ({ page }) => {
  let checks = 0, deletes = 0, cleaned = false
  await page.route('**/api/**', async route => {
    const path = new URL(route.request().url()).pathname
    if (path === `/api/projects/${project}`) return route.fulfill({ json: { id: project, name: '回收站清理验收', archived: false, image_count: 10, category_count: 2, task: 'detect', updated_at: stamp } })
    if (path.endsWith('/thumbnail')) return route.fulfill({ contentType: 'image/svg+xml', body: '<svg xmlns="http://www.w3.org/2000/svg" width="92" height="68"><rect width="92" height="68" fill="#b8c7d8"/></svg>' })
    if (path.endsWith('/recycle-bin')) return route.fulfill({ json: { total: cleaned ? 2 : 3, page: 1, page_size: 48, summary: { images: cleaned ? 2 : 3, bytes: 6000, reclaimable: cleaned ? 0 : 1, retained: 1, blocked: 1 }, items: [
      ...(!cleaned ? [{ id: free, filename: '待清理.png', size_bytes: 2000, can_purge: true, retention: 'reclaimable', reason: '无历史引用，可永久删除原图及当前标注', deleted_at: stamp, references: [] }] : []),
      { id: retained, filename: '历史样本.png', size_bytes: 2000, can_purge: false, retention: 'retained', reason: '数据集「基准 V1」仍在使用原图', deleted_at: stamp, references: [{ kind: 'dataset_version', id: 'v1', name: '基准 V1' }] },
      { id: occupied, filename: '正在打包.png', size_bytes: 2000, can_purge: false, retention: 'blocked', reason: '项目正在导出', deleted_at: stamp, references: [{ kind: 'project-transfer', id: 't1', name: '项目导出' }] },
    ] } })
    if (path.endsWith('/purge-preview')) {
      checks++
      expect(route.request().postDataJSON()).toEqual({ image_ids: [free, retained, occupied] })
      if (checks === 1) return route.fulfill({ status: 503, json: { message: '引用检查暂不可用' } })
      return route.fulfill({ json: { selected_count: 3, eligible_ids: [free], retained_count: 1, blocked_count: 1, estimated_bytes: 2097152, estimate_complete: true, skipped: [
        { id: retained, filename: '历史样本.png', reason: '数据集「基准 V1」仍在使用原图' },
        { id: occupied, filename: '正在打包.png', reason: '项目正在导出' },
      ] } })
    }
    if (path.endsWith('/purge')) {
      deletes++
      // Even if the other two references disappear now, they weren't confirmed for deletion.
      expect(route.request().postDataJSON()).toEqual({ image_ids: [free] })
      if (deletes === 1) return route.fulfill({ status: 503, json: { message: '清理结果暂未收到' } })
      cleaned = true
      return route.fulfill({ json: { results: [{ image_id: free, state: 'completed', released_bytes: 2097152, error: '' }], skipped: [] } })
    }
    return route.fulfill({ status: 404, json: { message: '未匹配' } })
  })
  await page.goto(`/projects/${project}/recycle-bin`)
  await expect(page.getByText('数据集「基准 V1」仍在使用原图')).toBeVisible()
  await expect(page.getByText('项目正在导出', { exact: true })).toBeVisible()
  await page.getByRole('checkbox', { name: '全选当前页' }).check()
  await page.getByRole('button', { name: '永久删除所选图片' }).click()
  const dialog = page.getByRole('dialog', { name: '永久删除图片' })
  await expect(dialog).toContainText('引用检查暂不可用')
  await expect(dialog.getByRole('button', { name: '确认永久删除' })).toBeDisabled()
  await dialog.getByRole('button', { name: '重新检查', exact: true }).click()
  await expect(dialog.locator('.purge-summary')).toContainText('3 张')
  await expect(dialog.locator('.purge-summary')).toContainText('1 张')
  await expect(dialog.locator('.purge-summary')).toContainText('2 张')
  await expect(dialog).toContainText('2.0 MiB')
  await expect(dialog).toContainText('无法恢复')
  await page.screenshot({ path: 'var/verification/recycle-purge-preview.png', fullPage: true })
  await dialog.getByRole('button', { name: '取消', exact: true }).click()
  expect(deletes).toBe(0)
  await page.getByRole('button', { name: '永久删除所选图片' }).click()
  await dialog.getByRole('button', { name: '确认永久删除' }).click()
  await expect(dialog).toContainText('清理结果暂未收到')
  await dialog.getByRole('button', { name: '确认永久删除' }).click()
  await expect(dialog).toHaveCount(0)
  await expect(page.getByText(/累计确认释放 2.0 MiB/)).toBeVisible()
  await expect(page.getByRole('checkbox', { name: /^选择回收站图片/ })).toHaveCount(2)
  expect(deletes).toBe(2)
})
