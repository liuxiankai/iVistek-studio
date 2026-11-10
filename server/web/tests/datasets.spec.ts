import { expect, test, type Page, type APIRequestContext } from '@playwright/test'
import { randomUUID } from 'node:crypto'

async function setup(page: Page, request: APIRequestContext) {
  const project = await (await request.post('/api/projects', { data: { name: `数据版本验收 ${randomUUID().slice(0, 8)}` } })).json()
  const base = `/api/projects/${project.id}`
  const category = await (await request.post(`${base}/categories`, { data: { name: 'valve', description: '阀体', color: '#3468db' } })).json()
  const batch = await (await request.post(`${base}/imports`, { data: { name: '版本验收图片' } })).json()
  await page.goto('/projects')
  for (let index = 0; index < 5; index++) {
    const bytes = await page.evaluate(index => {
      const canvas = document.createElement('canvas'); canvas.width = 320; canvas.height = 240
      const ctx = canvas.getContext('2d')!; ctx.fillStyle = `rgb(${140 + index * 10},180,200)`; ctx.fillRect(0, 0, 320, 240); ctx.fillStyle = '#627890'; ctx.fillRect(80, 60, 160, 120)
      return canvas.toDataURL('image/png').split(',')[1]!
    }, index)
    expect((await request.put(`${base}/imports/${batch.id}/files/${randomUUID()}?filename=part-${index}.png`, { data: Buffer.from(bytes, 'base64') })).ok()).toBe(true)
  }
  await request.post(`${base}/imports/${batch.id}/submit`)
  await expect.poll(async () => (await (await request.get(`${base}/images`)).json()).total).toBe(5)
  const images = (await (await request.get(`${base}/images`)).json()).items
  for (const image of images) {
    expect((await request.put(`${base}/images/${image.id}/annotation`, { data: { task: 'detect', revision: 0, mutation_id: randomUUID(), state: 'completed', objects: [{ id: randomUUID(), category_id: category.id, kind: 'bbox', x: 0.25, y: 0.25, width: 0.5, height: 0.5 }] } })).ok()).toBe(true)
  }
  await page.goto(`/projects/${project.id}/datasets`)
  return { project, base, category, images }
}

test('create immutable version, inspect frozen boxes, export and iterate with stable classes', async ({ page, request }) => {
  test.skip(!process.env.IVISTEK_LIVE, 'Requires isolated backend')
  const { base, category, images } = await setup(page, request)
  await page.getByRole('button', { name: '创建版本', exact: true }).click()
  let dialog = page.getByRole('dialog', { name: '创建数据集版本', exact: true })
  await dialog.getByRole('textbox', { name: '版本名称' }).fill('V1 现场首批')
  await dialog.getByRole('button', { name: '运行检查', exact: true }).click()
  await expect(dialog.locator('.dataset-counts')).toContainText('训练集4')
  await expect(dialog.locator('.dataset-counts')).toContainText('验证集1')
  await dialog.getByRole('button', { name: '创建版本', exact: true }).click()
  await expect(dialog).toHaveCount(0)
  await expect(page.locator('.dataset-detail')).toContainText('V1 现场首批')
  const version = (await (await request.get(`${base}/datasets`)).json()).items[0]
  await request.put(`${base}/categories/${category.id}`, { data: { name: 'A01', description: '修改后的说明', color: '#327b5b' } })
  await request.put(`${base}/images/${images[0].id}/annotation`, { data: { task: 'detect', revision: 1, mutation_id: randomUUID(), state: 'empty', objects: [] } })
  await page.reload()
  await expect(page.locator('.dataset-detail .dataset-category-table')).toContainText('valve')
  const snapshot = page.getByRole('button', { name: `查看版本图片 ${images[0].filename}`, exact: true })
  await snapshot.click()
  await expect(page.locator('.dataset-snapshot-canvas [data-box-id]')).toHaveCount(1)
  await page.keyboard.press('Escape')
  const download = page.waitForEvent('download')
  await page.getByRole('button', { name: '导出 YOLO', exact: true }).click()
  const file = await download
  expect(file.suggestedFilename()).toBe(`dataset-${version.id}.zip`)
  expect(await file.failure()).toBeNull()
  await page.getByRole('button', { name: '创建迭代版本', exact: true }).click()
  dialog = page.getByRole('dialog', { name: '创建迭代版本', exact: true })
  await dialog.getByRole('textbox', { name: '版本名称' }).fill('V2 标注修正')
  await dialog.getByRole('button', { name: '运行检查', exact: true }).click()
  await expect(dialog.locator('.dataset-category-table')).toContainText('A01')
  await expect(dialog).toContainText('保留 5 张')
  const acknowledge = dialog.getByRole('checkbox')
  if (await acknowledge.count()) await acknowledge.check()
  await dialog.getByRole('button', { name: '创建版本', exact: true }).click()
  await expect(dialog).toHaveCount(0)
  await expect(page.locator('.dataset-detail')).toContainText('V2 标注修正')
  await page.setViewportSize({ width: 1366, height: 768 })
  await page.evaluate(() => window.scrollTo(0, 0))
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  await page.screenshot({ path: 'var/verification/dataset-versions.png', fullPage: true })
  const v1row = page.getByRole('row').filter({ hasText: 'V1 现场首批' }).first()
  await v1row.getByRole('button', { name: '查看版本' }).click()
  await page.getByRole('button', { name: '删除版本', exact: true }).click()
  await page.getByRole('button', { name: '确认删除版本', exact: true }).click()
  await expect(page.getByRole('dialog').getByRole('alert')).toContainText('其他版本')
  await page.getByRole('button', { name: '保留版本', exact: true }).click()
})

test('stale preview requires recheck and failed checks cannot create a version', async ({ page, request }) => {
  test.skip(!process.env.IVISTEK_LIVE, 'Requires isolated backend')
  const { base, category, images } = await setup(page, request)
  await page.getByRole('button', { name: '创建版本', exact: true }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('textbox', { name: '版本名称' }).fill('V1 复查')
  await dialog.getByRole('button', { name: '运行检查', exact: true }).click()
  await expect(dialog.getByRole('button', { name: '创建版本', exact: true })).toBeEnabled()
  await request.put(`${base}/categories/${category.id}`, { data: { name: 'valve', description: '新的说明', color: '#3468db' } })
  await dialog.getByRole('button', { name: '创建版本', exact: true }).click()
  await expect(dialog.getByRole('alert')).toContainText('已变化')
  expect((await (await request.get(`${base}/datasets`)).json()).total).toBe(0)
  for (const image of images) await request.put(`${base}/images/${image.id}/annotation`, { data: { task: 'detect', revision: 1, mutation_id: randomUUID(), state: 'draft', objects: [] } })
  await dialog.getByRole('button', { name: '重新检查', exact: true }).click()
  await expect(dialog.getByRole('alert').filter({ hasText: '需处理后才能创建' })).toContainText('训练集为空')
  await expect(dialog.getByRole('button', { name: '创建版本', exact: true })).toBeDisabled()
})
