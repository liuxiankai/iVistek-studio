import { test, expect } from '@playwright/test'

test('project deletion requires exact name, shows blockers, and removes recent navigation', async ({
  page,
}) => {
  const id = '11111111111141118111111111111111'
  const project = {
    id,
    name: '待删除项目',
    description: '',
    task: 'detect',
    archived: false,
    image_count: 5,
    category_count: 2,
    created_at: '2026-11-24T00:00:00Z',
    updated_at: '2026-11-24T00:00:00Z',
  }
  const requests: unknown[] = []
  await page.route('**/api/**', async (route) => {
    const url = new URL(route.request().url())
    if (url.pathname === `/api/projects/${id}`) {
      if (route.request().method() === 'DELETE') {
        requests.push(route.request().postDataJSON())
        if (requests.length === 1)
          return route.fulfill({ status: 405, json: { detail: 'Method Not Allowed' } })
        if (requests.length === 2)
          return route.fulfill({
            status: 409,
            json: { message: '检测应用「工位一」仍引用此项目，请先修改方案或删除应用' },
          })
        return route.fulfill({ status: 202, json: { state: 'pending' } })
      }
      return route.fulfill({ json: project })
    }
    if (url.pathname === '/api/projects')
      return route.fulfill({ json: { items: [], total: 0, page: 1, page_size: 12 } })
    return route.fulfill({ status: 404, json: { message: 'not found' } })
  })
  await page.goto(`/projects/${id}/settings`)
  await page.getByRole('button', { name: '删除项目', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '删除项目', exact: true })
  await expect(dialog).toContainText('无法撤销')
  const confirm = dialog.getByRole('button', { name: '永久删除' })
  await expect(confirm).toBeDisabled()
  await dialog.getByRole('textbox', { name: '确认删除的项目名称' }).fill('wrong')
  await expect(confirm).toBeDisabled()
  await dialog.getByRole('textbox', { name: '确认删除的项目名称' }).fill(project.name)
  await confirm.click()
  await expect(dialog.getByRole('alert').filter({ hasText: '后端尚未加载' })).toBeVisible()
  await confirm.click()
  await expect(dialog.getByRole('alert').filter({ hasText: '工位一' })).toBeVisible()
  await confirm.click()
  await expect(page).toHaveURL(/\/projects$/)
  expect(requests).toEqual([{ name: project.name }, { name: project.name }, { name: project.name }])
  await expect(
    page
      .getByRole('navigation', { name: '最近访问的项目' })
      .getByRole('link', { name: project.name }),
  ).toHaveCount(0)
})
