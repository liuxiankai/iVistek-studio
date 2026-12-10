import { controlLabel } from './fixtures/control-label'
import { expect, test } from '@playwright/test'
import type { ModelExport } from '../src/features/training/api'

const projectId = '11111111111111111111111111111111'
const modelId = '22222222222222222222222222222222'
const exportId = '33333333333333333333333333333333'
const project = {
  id: projectId,
  name: '导出测试',
  archived: false,
  task: 'detect',
  image_count: 2,
  category_count: 1,
}
const model = {
  id: modelId,
  project_id: projectId,
  name: '模型 V1',
  image_size: 320,
  metrics: {},
  size_bytes: 1024,
  created_at: '2026-11-08T01:00:00Z',
}

test('ONNX export retains retry ID, survives dialog reopen, downloads and cancels', async ({
  page,
}) => {
  let job: ModelExport | undefined
  const submissions: { request_id: string; image_size: number; dynamic: boolean }[] = []
  const pageErrors: string[] = []
  page.on('pageerror', (error) => pageErrors.push(error.message))
  await page.route('**/api/**', async (route) => {
    const path = new URL(route.request().url()).pathname
    if (path === `/api/projects/${projectId}`) return route.fulfill({ json: project })
    if (path.endsWith('/models')) return route.fulfill({ json: { items: [model], total: 1 } })
    if (path.endsWith('/training')) return route.fulfill({ json: { items: [], total: 0 } })
    if (path.endsWith('/exports')) {
      if (route.request().method() === 'POST') {
        const body = route.request().postDataJSON()
        submissions.push(body)
        if (submissions.length === 1)
          return route.fulfill({ status: 503, json: { message: '连接中断，请重试' } })
        job = {
          id: exportId,
          model_id: modelId,
          state: 'queued',
          options: body,
          cancel_requested: false,
          error: '',
          log_tail: '',
          size_bytes: 0,
          created_at: model.created_at,
        }
        return route.fulfill({ status: 201, json: job })
      }
      return route.fulfill({
        json: { items: job ? [job] : [], total: job ? 1 : 0, page: 1, page_size: 20 },
      })
    }
    if (path.endsWith('/download'))
      return route.fulfill({
        body: 'onnx-model',
        headers: {
          'Content-Type': 'application/octet-stream',
          'Content-Disposition': 'attachment; filename="model.onnx"',
        },
      })
    if (path.endsWith('/cancel') && job) {
      job = { ...job, state: 'cancelled', cancel_requested: true }
      return route.fulfill({ json: job })
    }
    return route.fulfill({ status: 404, json: { message: '未找到' } })
  })
  await page.goto(`/projects/${projectId}/training`)
  await page.getByRole('button', { name: '导出 ONNX', exact: true }).click()
  let dialog = page.getByRole('dialog', { name: '导出 ONNX' })
  await expect(dialog.getByRole('spinbutton', { name: '输入尺寸', exact: true })).toHaveValue('320')
  await dialog.getByRole('spinbutton', { name: '输入尺寸', exact: true }).fill('641')
  await controlLabel(dialog.getByRole('switch', { name: '动态输入尺寸' })).click()
  await expect(dialog.getByRole('button', { name: '开始导出' })).toBeDisabled()
  await dialog.getByRole('spinbutton', { name: '输入尺寸', exact: true }).fill('640')
  await dialog.getByRole('button', { name: '开始导出' }).click()
  await expect(dialog.getByRole('alert').filter({ hasText: '连接中断' })).toBeVisible()
  await dialog.getByRole('button', { name: '开始导出' }).click()
  await expect(dialog).toContainText('等待转换')
  expect(submissions[0]).toEqual(submissions[1])
  expect(submissions[1]?.dynamic).toBe(true)
  await dialog.getByRole('button', { name: '关闭', exact: true }).click()
  expect(job?.state).toBe('queued')
  job = { ...job!, state: 'succeeded', size_bytes: 3456789, log_tail: 'ONNX 转换与结构校验完成。' }
  await page.getByRole('button', { name: '导出 ONNX', exact: true }).click()
  dialog = page.getByRole('dialog', { name: '导出 ONNX' })
  await expect(dialog).toContainText('导出完成')
  const download = page.waitForEvent('download')
  await dialog.getByRole('link', { name: '下载 ONNX' }).click()
  expect((await download).suggestedFilename()).toBe('model.onnx')
  await page.screenshot({ path: 'var/verification/model-export.png', fullPage: true })
  await dialog.getByRole('button', { name: '开始导出' }).click()
  await dialog.getByRole('button', { name: '取消导出' }).click()
  await expect(dialog).toContainText('已取消')
  expect(pageErrors).toEqual([])
})

test('archived model shows export history but cannot create a new export', async ({ page }) => {
  await page.route('**/api/**', (route) => {
    const path = new URL(route.request().url()).pathname
    if (path === `/api/projects/${projectId}`)
      return route.fulfill({ json: { ...project, archived: true } })
    return route.fulfill({
      json: {
        items: path.endsWith('/models') ? [model] : [],
        total: path.endsWith('/models') ? 1 : 0,
      },
    })
  })
  await page.goto(`/projects/${projectId}/training`)
  await page.getByRole('button', { name: '导出 ONNX', exact: true }).click()
  await expect(page.getByRole('dialog')).toContainText('导出记录')
  await expect(page.getByRole('button', { name: '开始导出' })).toHaveCount(0)
})
