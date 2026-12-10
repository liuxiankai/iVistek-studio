import { expect, test } from '@playwright/test'

test('project form validates, retains failed input and prevents closing during save', async ({ page }) => {
  let submissions = 0
  let finishSave: (() => void) | undefined
  const waiting = new Promise<void>((resolve) => { finishSave = resolve })
  await page.route('**/api/projects?*', (route) => route.fulfill({ json: { items: [], total: 0, page: 1, page_size: 12 } }))
  await page.route('**/api/projects', async (route) => {
    submissions++
    await waiting
    await route.fulfill({ status: 409, json: { message: '项目名称已存在' } })
  })
  await page.goto('/projects')
  await page.getByRole('button', { name: '创建项目' }).first().click()
  const dialog = page.getByRole('dialog', { name: '创建项目' })
  const name = dialog.getByRole('textbox', { name: '项目名称' })
  await expect(name).toBeFocused()
  await name.press('Enter')
  await expect(dialog.getByText('请输入项目名称', { exact: true })).toBeVisible()
  expect(submissions).toBe(0)
  await name.fill('制动阀检测')
  await name.press('Enter')
  await expect(dialog.getByRole('button', { name: '正在保存…' })).toBeDisabled()
  await page.keyboard.press('Escape')
  await expect(dialog).toBeVisible()
  await expect(dialog.getByRole('button', { name: '关闭弹窗' })).toBeDisabled()
  await expect(name).toBeDisabled()
  expect(submissions).toBe(1)
  finishSave!()
  await expect(dialog.getByRole('alert')).toContainText('项目名称已存在')
  await expect(name).toHaveValue('制动阀检测')
  await expect(name).toBeEnabled()
  await expect(dialog.getByText('请输入项目名称', { exact: true })).toBeHidden()
  await page.screenshot({ path: 'var/verification/naive-project-form.png', fullPage: true })
  await page.keyboard.press('Escape')
  await expect(dialog).toHaveCount(0)
})


