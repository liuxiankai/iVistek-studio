import { expect, test } from '@playwright/test'

test('page jump, first/last and size changes retain filters and request correct slices', async ({ page }) => {
  const requests: URLSearchParams[] = []
  await page.route('**/api/projects?*', async route => {
    const query = new URL(route.request().url()).searchParams
    requests.push(query)
    const current = Number(query.get('page'))
    const size = Number(query.get('page_size'))
    const total = query.get('search') === 'empty' ? 0 : 125
    await route.fulfill({ json: {
      items: Array.from({ length: Math.min(size, Math.max(0, total - (current - 1) * size)) }, (_, index) => ({
        id: String((current - 1) * size + index).padStart(32, '0'),
        name: `项目 ${(current - 1) * size + index + 1}`, task: 'detect', archived: false,
        description: '', image_count: 0, category_count: 0,
        created_at: '2026-11-26T01:00:00Z', updated_at: '2026-11-26T01:00:00Z',
      })), total, page: current, page_size: size,
    } })
  })
  await page.goto('/projects')
  const pagination = page.getByRole('navigation', { name: '项目分页' })
  await expect(pagination).toContainText('第 1–12 个')
  await expect(pagination.getByRole('button', { name: '上一页', exact: true })).toBeDisabled()
  await pagination.getByRole('button', { name: '页 11', exact: true }).click()
  await expect(pagination).toContainText('第 121–125 个')
  await expect(page.getByRole('list', { name: '工作空间项目' }).getByRole('link')).toHaveCount(5)
  await expect(pagination.getByRole('button', { name: '下一页', exact: true })).toBeDisabled()
  await pagination.getByRole('button', { name: '页 1', exact: true }).click()
  await expect(pagination).toContainText('第 1–12 个')
  const input = pagination.getByRole('textbox',{name:'页',exact:true})
  await input.fill('5')
  await input.press('Enter')
  await expect(pagination).toContainText('第 49–60 个')
  const count = requests.length
  await pagination.getByLabel('每页项目数').click()
  await page.getByRole('option',{name:'24 条/页',exact:true}).click()
  await expect(pagination).toContainText('第 1–24 个')
  expect(requests.length).toBe(count + 1)
  expect(requests.at(-1)?.get('page_size')).toBe('24')
  await expect(page.getByRole('list', { name: '工作空间项目' }).getByRole('link')).toHaveCount(24)
  await page.getByRole('textbox', { name: '搜索项目' }).fill('零件')
  await page.getByRole('button', { name: '搜索', exact: true }).click()
  await pagination.getByRole('button', { name: '页 6', exact: true }).click()
  await expect(pagination).toContainText('第 121–125 个')
  expect(requests.at(-1)?.get('search')).toBe('零件')
  await page.setViewportSize({ width: 1920, height: 1080 })
  await page.screenshot({ path: 'var/verification/pagination-desktop.png', fullPage: true })
  await page.getByRole('textbox', { name: '搜索项目' }).fill('empty')
  await page.getByRole('button', { name: '搜索', exact: true }).click()
  await expect(pagination).toHaveCount(0)
  expect(requests.at(-1)?.get('page')).toBe('1')
})
