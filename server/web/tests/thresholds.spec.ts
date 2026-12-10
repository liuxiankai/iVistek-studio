import { expect, test } from '@playwright/test'
import type { ValidationRun } from '../src/features/validation/api'
const projectId = '1'.repeat(32), sourceId = '2'.repeat(32), modelId = '3'.repeat(32), datasetId = '4'.repeat(32), imageId = '5'.repeat(32)
const runtime = { ultralytics: '8.4.202', torch: '2.11.0', cuda: '12.6', device: 'cuda:0', device_name: '测试 GPU', precision: 'fp32', preprocessing: 'exif-bgr-square114-v1', postprocessing: 'single-class-aware-iou0.7-max1000-v1' }
const metrics = { tp: 80, fp: 20, fn: 20, precision: .8, recall: .8, f1: .8 }
const source: ValidationRun = { id: sourceId, project_id: projectId, model_id: modelId, dataset_id: datasetId, name: '现场验证', state: 'succeeded', completed: 100, total: 100, cancel_requested: false, error: '', created_at: '2026-12-01T01:00:00Z', options: { request_id: sourceId, model_id: modelId, dataset_id: datasetId, name: '现场验证', split: 'val', confidence: .25, image_size: 640, match_iou: .5, device: 'auto' }, context: { model_name: '候选模型 V2', dataset_name: '固定验证集', categories: [], warnings: [], training_overlap: 0 }, report: { ...metrics, categories: [] } }

test('threshold analysis retries exact sweep, charts only complete evidence and opens affected images', async ({ page }) => {
  const errors: string[] = [], ids: string[] = [], queries: string[] = []
  page.on('pageerror', error => errors.push(error.message))
  let tasks: (ValidationRun & { reason: string })[] = []
  let done = false
  const project = { id: projectId, name: '阈值分析验证', task: 'detect', archived: false, image_count: 100, category_count: 1 }
  await page.route('**/api/**', route => {
    const url = new URL(route.request().url()), path = url.pathname
    if (path === `/api/projects/${projectId}`) return route.fulfill({ json: project })
    if (path.endsWith('/validation-baseline')) return route.fulfill({ json: { run: null } })
    if (path.endsWith('/threshold-sweep')) {
      ids.push(route.request().postDataJSON().request_id)
      tasks = [.1, .25, .4, .6].map((confidence, i) => ({ ...source, id: String(i+6).repeat(32), state: 'queued', completed: 0, options: { ...source.options, confidence }, context: { ...source.context, runtime, evaluator: 'confidence-greedy-same-class-iou-v1', limited_images: i === 0 ? 1 : 0 }, report: { ...metrics, tp: 90-i*10, fp: 30-i*8, fn: 10+i*10, precision: .75+i*.05, recall: .9-i*.1, f1: .82-i*.03, categories: [] }, reason: '' }))
      if (ids.length === 1) return route.fulfill({ status: 503, json: { message: '提交响应丢失，请重试' } })
      return route.fulfill({ json: { items: tasks } })
    }
    if (path.endsWith('/thresholds')) return route.fulfill({ json: { source, reference: done ? { ...tasks[1], state: 'succeeded', completed: 100 } : source, items: tasks.map(run => ({ ...run, state: done ? 'succeeded' : 'queued', completed: done ? 100 : 0, reason: done ? '' : '仅支持完整结束且成功的验证记录' })), total: tasks.length, truncated: false } })
    if (path.endsWith('/threshold-comparison')) {
      queries.push(url.search)
      return route.fulfill({ json: { candidate: tasks[2], baseline: tasks[1], changes: { total: 100, fewer: 5, more: 10, equal: 70, tradeoff: 15, limited: 0 }, warnings: [], images: { items: [{ image_id: imageId, filename: '遮挡样本.png', baseline: {tp:1,fp:1,fn:0}, candidate:{tp:0,fp:0,fn:1} }], total: 1, page: 1, page_size: 24 } } })
    }
    if (path.endsWith('/thumbnail') || path.endsWith('/original')) return route.fulfill({ contentType:'image/svg+xml', body:'<svg xmlns="http://www.w3.org/2000/svg" width="800" height="500"><rect width="800" height="500" fill="#d3dce7"/><rect x="240" y="150" width="260" height="170" rx="22" fill="#8293a8"/></svg>' })
    if (path.endsWith(`/images/${imageId}`)) return route.fulfill({ json: { image_id: imageId, filename:'遮挡样本.png', width:800, height:500, truth:[], predictions:[], elapsed_ms: 20, limit_reached: false } })
    if (path.endsWith(`/validations/${sourceId}`)) return route.fulfill({ json: source })
    if (path.endsWith('/validations')) return route.fulfill({ json: { items:[source], total:1 } })
    return route.fulfill({ json: { items:[], total:0 } })
  })
  await page.setViewportSize({ width:1600, height:1100 })
  await page.goto(`/projects/${projectId}/validation`)
  await expect(page.getByText('验证口径与实际运行环境 · 未记录')).toBeVisible()
  await page.getByRole('button', { name:'阈值分析', exact:true }).click()
  const dialog = page.getByRole('dialog', { name:'阈值分析', exact:true })
  await expect(dialog).toContainText('尚无阈值分析任务')
  await dialog.getByRole('button', {name:'运行常用阈值（4 次）'}).click()
  await expect(dialog.getByRole('alert')).toContainText('提交响应丢失')
  await dialog.getByRole('button', {name:'运行常用阈值（4 次）'}).click()
  expect(ids[1]).toBe(ids[0])
  await expect(dialog.getByRole('button',{name:'取消',exact:true})).toHaveCount(4)
  await expect(dialog.getByRole('img',{name:'置信度与精确率召回率F1曲线'})).toHaveCount(0)
  done = true
  await dialog.getByRole('button',{name:'刷新结果'}).click()
  await expect(dialog.getByRole('img',{name:'置信度与精确率召回率F1曲线'})).toBeVisible()
  await expect(dialog).toContainText('曲线和数量可能受截断影响')
  await dialog.getByRole('row').filter({has:page.getByRole('cell',{name:'0.4',exact:true})}).getByRole('button',{name:'查看变化图片'}).click()
  await expect(dialog).toContainText('阈值 0.25 → 0.4')
  await dialog.getByLabel('阈值变化筛选').click()
  await page.getByRole('option',{name:'漏检增加的图片',exact:true}).click()
  await expect.poll(() => queries.at(-1)).toContain('kind=fn_more')
  await dialog.getByLabel('每页数量',{exact:true}).click()
  await page.getByRole('option',{name:'48 条/页',exact:true}).click()
  await expect.poll(() => queries.at(-1)).toContain('page_size=48')
  await dialog.screenshot({ path:'var/verification/threshold-analysis.png' })
  await dialog.getByRole('button',{name:'查看阈值变化 遮挡样本.png'}).click()
  const viewer = page.getByRole('dialog',{name:'同图阈值对比',exact:true})
  await expect(viewer).toContainText('阈值 0.25')
  await expect(viewer).toContainText('阈值 0.4')
  await page.keyboard.press('Escape')
  await expect(viewer).toHaveCount(0)
  await page.keyboard.press('Escape')
  await page.reload()
  await page.getByRole('button',{name:'阈值分析',exact:true}).click()
  await expect(dialog.getByRole('img',{name:'置信度与精确率召回率F1曲线'})).toBeVisible()
  expect(errors).toEqual([])
})
