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

test('category picker, batch filter and upload keyboard trigger remain usable', async ({ page }) => {
  const project = { id: 'visual-check', name: '制动阀零件检测', description: '现场样本与类别配置', task: 'detect', archived: false, image_count: 0, category_count: 1, created_at: '2026-11-04T00:00:00Z', updated_at: '2026-11-04T00:00:00Z' }
  const category = { id: 'valve', project_id: project.id, name: 'valve', description: '阀体', color: '#3468db', created_at: project.created_at }
  let savedColor = ''
  await page.route('**/api/projects/visual-check', (route) => route.fulfill({ json: project }))
  await page.route('**/api/projects/visual-check/categories', (route) => route.fulfill({ json: [category] }))
  await page.route('**/api/projects/visual-check/categories/valve', async (route) => {
    savedColor = route.request().postDataJSON().color
    await route.fulfill({ json: { ...category, color: savedColor } })
  })
  await page.route('**/api/projects/visual-check/imports', (route) => route.fulfill({ json: [{ id: 'batch-a', name: '现场首批样本', state: 'completed', total: 0, succeeded: 0, duplicate: 0, failed: 0, pending: 0, created_at: project.created_at }] }))
  await page.route('**/api/projects/visual-check/images?*', (route) => route.fulfill({ json: { items: [], total: 0, page: 1, page_size: 48 } }))
  await page.goto('/projects/visual-check/categories')
  await page.getByRole('button', { name: '编辑类别 valve' }).click()
  const dialog = page.getByRole('dialog', { name: '编辑类别' })
  await dialog.getByLabel('选择类别颜色').click()
  await expect(dialog.locator('.n-color-picker-panel')).toBeVisible()
  await dialog.locator('.n-color-picker-swatch').nth(1).click()
  await dialog.locator('.n-color-picker-panel').getByRole('button', { name: '确认' }).click()
  await dialog.getByRole('button', { name: '保存类别' }).click()
  await expect(dialog).toHaveCount(0)
  expect(savedColor.toLowerCase()).toBe('#327b5b')
  await page.getByRole('navigation', { name: '项目导航', exact: true }).getByRole('link', { name: '数据与标注' }).click()
  await page.locator('.batch-filter').click()
  await page.getByText('现场首批样本', { exact: true }).click()
  await expect(page.getByRole('heading', { name: '没有匹配的图片' })).toBeVisible()
  await page.getByRole('link', { name: '导入记录', exact: true }).click()
  const picker = page.waitForEvent('filechooser')
  await page.getByRole('button', { name: '选择或拖放图片' }).focus()
  await page.keyboard.press('Enter')
  await (await picker).setFiles([{ name: 'sample.png', mimeType: 'image/png', buffer: Buffer.from('validation-fixture') }])
  await expect(page.getByText('已选择 1 张图片', { exact: true })).toBeVisible()
})
