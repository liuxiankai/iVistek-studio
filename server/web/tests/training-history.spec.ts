import { expect, test } from '@playwright/test'
import type { TrainingTask } from '../src/features/training/api'

const projectId = '1'.repeat(32), taskId = '2'.repeat(32), datasetId = '3'.repeat(32)
test('history persists across reload, separates final score and exposes missing history', async ({ page }) => {
  const errors: string[] = []
  page.on('pageerror', error => errors.push(error.message))
  const project = { id: projectId, name: '训练过程验证', task: 'detect', archived: false, image_count: 120, category_count: 2 }
  const task: TrainingTask = {
    id: taskId, project_id: projectId, dataset_id: datasetId, base_model_id: null,
    name: '第二轮 · 增补小目标样本', state: 'succeeded', epoch: 12, error: '', log_tail: '训练完成', cancel_requested: false,
    options: { request_id: taskId, dataset_id: datasetId, name: '第二轮', base_model_id: null, preset: 'yolo26n.pt', epochs: 12, image_size: 640, batch: 8, device: 'auto', seed: 42 },
    metrics: { 'metrics/mAP50(B)': 0.91 }, created_at: '2026-12-01T01:00:00Z', updated_at: '2026-12-01T01:10:00Z',
    evidence: { best_epoch: 10, final_evaluated: true, runtime: { device: 'cuda:0', device_name: '测试设备', ultralytics: '8.4.202', amp: 'true', validation_revision: 'square-single-class-v1' }, history: Array.from({ length: 12 }, (_, index) => ({ epoch: index + 1, elapsed_seconds: (index + 1) * 12, metrics: { 'metrics/mAP50(B)': 0.5 + index * 0.03, 'metrics/mAP50-95(B)': 0.3 + index * 0.025, 'metrics/precision(B)': 0.55 + index * 0.025, 'metrics/recall(B)': 0.48 + index * 0.03, 'train/box_loss': 2 / (index + 1), 'val/box_loss': 2.2 / (index + 1), 'train/cls_loss': 1.5 / (index + 1), 'val/cls_loss': 1.8 / (index + 1), 'lr/pg0': 0.001 } })) },
  }
  await page.route('**/api/**', route => {
    const path = new URL(route.request().url()).pathname
    if (path === `/api/projects/${projectId}`) return route.fulfill({ json: project })
    if (path.endsWith(`/training/${taskId}`)) return route.fulfill({ json: task })
    if (path.endsWith('/training')) return route.fulfill({ json: { items: [task], total: 1, page: 1, page_size: 20 } })
    if (path.endsWith(`/datasets/${datasetId}`)) return route.fulfill({ json: { id: datasetId, name: 'V2 小目标补充', report: { total: 120, splits: { train: 90, val: 30, test: 0 }, changes: {} } } })
    return route.fulfill({ json: { items: [], total: 0 } })
  })
  await page.setViewportSize({ width: 1600, height: 1100 })
  await page.goto(`/projects/${projectId}/training`)
  const history = page.getByRole('region', { name: '训练历史' })
  await expect(history).toContainText('第 10 轮')
  await expect(history.getByRole('img')).toHaveCount(2)
  await expect(page.locator('.training-metrics')).toContainText('91.0%')
  await expect(history).toContainText('83.00%')
  await history.getByRole('slider', { name: '查看训练轮次' }).fill('0')
  await expect(history).toContainText('50.00%')
  await page.reload()
  await expect(history).toContainText('第 10 轮')
  await history.scrollIntoViewIfNeeded()
  await history.screenshot({ path: 'var/verification/training-history.png' })
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  task.evidence = {}
  await page.reload()
  await expect(history).toContainText('此任务没有记录逐轮历史')
  await expect(history.getByRole('img')).toHaveCount(0)
  expect(errors).toEqual([])
})
