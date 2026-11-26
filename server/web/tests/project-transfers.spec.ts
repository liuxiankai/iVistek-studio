import { expect, test } from '@playwright/test'

const project = { id: 'a'.repeat(32), name: '零件项目', description: '', task: 'detect', archived: false, image_count: 3, category_count: 1, created_at: '2026-11-14', updated_at: '2026-11-14' }
const initial = { id: 'b'.repeat(32), direction: 'import', project_id: '', name: '迁移副本', state: 'uploading', total: 3, completed: 0, cancel_requested: 0, error: '' }

test('project import retains request identity on upload failure and shows server progress to completion', async ({ page }) => {
  let job = { ...initial }, created = false, uploads = 0
  const keys: string[] = []
  await page.route('**/api/projects?*', route => route.fulfill({ json: { items: [project], total: 1 } }))
  await page.route('**/api/project-transfers**', route => {
    const url = new URL(route.request().url())
    if (url.pathname.endsWith('/file')) {
      uploads++
      if (uploads === 1) return route.fulfill({ status: 503, json: { message: '上传失败，请重试' } })
      job = { ...job, state: 'running', completed: 1 }
      return route.fulfill({ json: job })
    }
    if (route.request().method() === 'POST') {
      keys.push(route.request().postDataJSON().request_id)
      created = true
      return route.fulfill({ json: job })
    }
    return route.fulfill({ json: created ? [job] : [] })
  })
  await page.goto('/projects')
  await page.getByRole('button', { name: '导入项目', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '导入项目' })
  await expect(dialog.getByRole('button', { name: '上传并导入' })).toBeDisabled()
  await dialog.getByLabel('项目文件包', { exact: true }).setInputFiles({ name: 'portable.zip', mimeType: 'application/zip', buffer: Buffer.from('archive') })
  await dialog.getByRole('textbox', { name: '新项目名称' }).fill('迁移副本')
  await dialog.getByRole('button', { name: '上传并导入' }).click()
  await expect(dialog.getByRole('alert')).toContainText('上传失败')
  await dialog.getByRole('button', { name: '上传并导入' }).click()
  await expect(dialog).toContainText('1 / 3 张')
  expect(keys[0]).toBe(keys[1])
  await dialog.getByRole('button', { name: '关闭弹窗' }).click()
  job = { ...job, state: 'succeeded', project_id: 'c'.repeat(32), completed: 3 }
  await page.getByRole('button', { name: '导入项目', exact: true }).click()
  await expect(dialog.getByRole('link', { name: '打开项目' })).toHaveAttribute('href', `/projects/${job.project_id}/images`)
  await page.screenshot({ path: 'var/verification/project-import.png', fullPage: true })
})

test('project export can be cancelled, reopened and downloaded when complete', async ({ page }) => {
  let job = { ...initial, direction: 'export', project_id: project.id, name: project.name, state: 'queued' }, created = false
  await page.route('**/api/projects/**', route => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith('/images')) return route.fulfill({ json: { items: [], total: 0 } })
    if (path.endsWith('/categories')) return route.fulfill({ json: [] })
    return route.fulfill({ json: project })
  })
  await page.route('**/api/project-transfers**', route => {
    if (route.request().url().endsWith('/cancel')) {
      job = { ...job, state: 'cancelled' }
      return route.fulfill({ json: job })
    }
    if (route.request().method() === 'POST') { created = true; return route.fulfill({ json: job }) }
    return route.fulfill({ json: created ? [job] : [] })
  })
  await page.goto(`/projects/${project.id}/images`)
  await page.getByRole('button', { name: '导出项目', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '导出项目' })
  await dialog.getByRole('button', { name: '生成项目包' }).click()
  await expect(dialog.getByRole('link', { name: '下载项目包' })).toHaveCount(0)
  await dialog.getByRole('button', { name: '取消任务' }).click()
  await expect(dialog).toContainText('已取消')
  await dialog.getByRole('button', { name: '关闭弹窗' }).click()
  job = { ...job, state: 'succeeded', completed: 3 }
  await page.getByRole('button', { name: '导出项目', exact: true }).click()
  await expect(dialog.getByRole('link', { name: '下载项目包' })).toHaveAttribute('href', `/api/project-transfers/${job.id}/download`)
  await page.screenshot({ path: 'var/verification/project-export.png', fullPage: true })
})

test('invalid project package reports failure without claiming success', async ({ page }) => {
  await page.route('**/api/projects?*', route => route.fulfill({ json: { items: [], total: 0 } }))
  await page.route('**/api/project-transfers', route => route.fulfill({ json: [{ ...initial, state: 'failed', error: '项目包损坏或格式不符合要求，请重新导出后导入' }] }))
  await page.goto('/projects')
  await page.getByRole('button', { name: '导入项目', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '导入项目' })
  await expect(dialog).toContainText('项目包损坏')
  await expect(dialog.getByRole('link', { name: '打开项目' })).toHaveCount(0)
})
