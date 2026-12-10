import { expect, test } from '@playwright/test'

test('AI task results show the pending review and retry only the failed image', async ({
  page,
}) => {
  const project = '1'.repeat(32)
  const id = '2'.repeat(32)
  const path = '/api/projects/' + project
  let retried = false
  const sample = { width: 100, height: 80, revision: 0, attempts: 1, result: {}, reviewed: false }
  await page.route('**/api/**', (route) => {
    const url = new URL(route.request().url()).pathname
    if (url === path)
      return route.fulfill({
        json: {
          id: project,
          name: '测试项目',
          task: 'detect',
          archived: false,
          image_count: 2,
          category_count: 1,
          updated_at: '2026-12-01',
        },
      })
    if (url === '/api/system/ai')
      return route.fulfill({ json: { model: '测试模型', base_url: '', enabled: true } })
    if (url === path + '/categories') return route.fulfill({ json: [] })
    if (url === path + '/ai/policy') return route.fulfill({ json: { allowed: true } })
    if (url === path + '/ai/jobs')
      return route.fulfill({
        json: [
          {
            id,
            state: retried ? 'running' : 'partial',
            completed: retried ? 1 : 2,
            total: 2,
            created_at: '2026-12-01',
          },
        ],
      })
    if (url === path + '/ai/jobs/' + id)
      return route.fulfill({
        json: {
          id,
          model: '测试模型',
          state: retried ? 'running' : 'partial',
          items: [
            { ...sample, id: 'one', image_id: 'one', filename: '待审.jpg', state: 'succeeded' },
            {
              ...sample,
              id: 'two',
              image_id: 'two',
              filename: '失败.jpg',
              state: retried ? 'queued' : 'failed',
              error: retried ? '' : '请求超时',
            },
          ],
        },
      })
    if (
      url === path + '/ai/jobs/' + id + '/items/two/retry' &&
      route.request().method() === 'POST'
    ) {
      retried = true
      return route.fulfill({ json: {} })
    }
    return route.fulfill({ status: 404, json: { message: '未匹配请求' } })
  })
  await page.goto('/projects/' + project + '/ai-tasks?job=' + id)
  const pending = page.getByRole('row').filter({ hasText: '待审.jpg' })
  const failed = page.getByRole('row').filter({ hasText: '失败.jpg' })
  await expect(pending.getByRole('button', { name: '审核候选' })).toBeEnabled()
  await expect(page.getByText('1 张待审核')).toBeVisible()
  await expect(failed).toContainText('请求超时')
  await failed.getByRole('button', { name: '重试（可能计费）' }).click()
  await expect(failed).toContainText('排队中')
  await expect(page.getByText('已处理 1 / 2 张')).toBeVisible()
})
