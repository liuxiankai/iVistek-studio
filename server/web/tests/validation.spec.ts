import { expect, test } from '@playwright/test'
import type { ValidationRun } from '../src/features/validation/api'

const projectId = '11111111111111111111111111111111', modelId = '22222222222222222222222222222222', datasetId = '33333333333333333333333333333333', categoryId = '44444444444444444444444444444444', runId = '55555555555555555555555555555555', imageId = '66666666666666666666666666666666'
const timestamp = '2026-11-05T01:00:00Z'
const category = { id: categoryId, name: 'valve', description: '阀体', color: '#3468db' }
const project = { id: projectId, name: '制动阀检测', task: 'detect', archived: false, description: '', image_count: 1000, category_count: 1, created_at: timestamp, updated_at: timestamp }
const model = { id: modelId, name: 'V2 阀体检测', dataset_id: datasetId, project_id: projectId, sha256: 'a'.repeat(64), size_bytes: 5500000, metrics: {}, created_at: timestamp, image_size: 960 }
const dataset = { id: datasetId, name: 'V2 现场数据', report: { total: 1000, splits: { train: 800, val: 200, test: 0 } } }
const metrics = { tp: 18, fp: 2, fn: 3, precision: 0.9, recall: 18 / 21, f1: 36 / 41 }
const record: ValidationRun = { id: runId, project_id: projectId, name: '现场数据复核', model_id: modelId, dataset_id: datasetId, state: 'succeeded', total: 200, completed: 200, cancel_requested: false, error: '', created_at: timestamp,
  options: { request_id: '77777777-7777-4777-8777-777777777777', name: '现场数据复核', model_id: modelId, dataset_id: datasetId, split: 'val', confidence: 0.25, match_iou: 0.5, image_size: 640, device: 'auto' },
  context: { model_name: model.name, dataset_name: dataset.name, categories: [category], warnings: [], training_overlap: 0 }, report: { ...metrics, categories: [{ ...category, ...metrics }] },
}
const detail = { image_id: imageId, filename: '工位样本-012.png', width: 800, height: 500, elapsed_ms: 25, limit_reached: false,
  truth: [{ id: 'truth-1', category_id: categoryId, x: 0.15, y: 0.2, width: 0.25, height: 0.45, confidence: null, status: 'tp' }, { id: 'truth-2', category_id: categoryId, x: 0.55, y: 0.4, width: 0.15, height: 0.3, confidence: null, status: 'fn' }],
  predictions: [{ id: 'pred-1', category_id: categoryId, x: 0.16, y: 0.21, width: 0.25, height: 0.43, confidence: 0.95, status: 'tp' }, { id: 'pred-2', category_id: categoryId, x: 0.78, y: 0.12, width: 0.15, height: 0.25, confidence: 0.64, status: 'fp' }],
}
const svg = '<svg xmlns="http://www.w3.org/2000/svg" width="800" height="500"><rect width="800" height="500" fill="#d9dee4"/><rect x="132" y="112" width="180" height="200" rx="18" fill="#8b98a6"/><circle cx="222" cy="208" r="50" fill="#bcc6d0"/><circle cx="222" cy="208" r="26" fill="#566676"/><rect x="445" y="205" width="109" height="139" rx="12" fill="#8b98a6"/><circle cx="500" cy="267" r="30" fill="#566676"/></svg>'

test('review iteration opens its frozen source and compares both label snapshots', async ({ page }) => {
  const errors: string[] = []
  page.on('pageerror', error => errors.push(error.message))
  const report = { ...dataset.report, objects:10, empty_images:0, groups:10, categories:[{...category,class_index:0,train:8,val:2,test:0}], errors:[], warnings:[], changes:{added:0,changed:2,retained:10,categories_added:0,categories_changed:0} }
  const source = {...dataset,project_id:projectId,report,created_at:timestamp,options:{train_percent:80,val_percent:20,test_percent:0,seed:42}}
  const revised = {...source, id:'a'.repeat(32), name:'复核后版本',base_version_id:datasetId,source_validation_id:runId}
  const items = ['corrected','confirmed','confirmed',null].map((status,i)=>({id:String(i+1).repeat(32),filename:`样本-${i+1}.png`,status,change:i===0 || !status?'changed':'unchanged',before_split:status?'val':'train',after_split:status?'val':'train'}))
  const before = {width:800,height:500,state:'completed',objects:[{...detail.truth[0],kind:'bbox'}]}
  await page.route('**/api/**', route=>{
    const url=new URL(route.request().url()),path=url.pathname
    if(path===`/api/projects/${projectId}`) return route.fulfill({json:project})
    if(path.endsWith('/reviews')) return route.fulfill({json:{items:[],total:0,page:1,page_size:48,counts:{total:3,pending:0,confirmed:2,corrected:1,resolved:3}}})
    if(path.endsWith(`/validations/${runId}`)) return route.fulfill({json:record})
    if(path.endsWith('/validations')) return route.fulfill({json:{items:[record],total:1}})
    if(path.endsWith('/datasets') && route.request().method()==='POST') {
      expect(route.request().postDataJSON()).toMatchObject({base_version_id:datasetId,source_validation_id:runId,name:revised.name})
      return route.fulfill({status:201,json:revised})
    }
    if(path.endsWith(`/datasets/${revised.id}`)) return route.fulfill({json:revised})
    if(path.endsWith('/datasets')) return route.fulfill({json:{items:[{...source,id:'9'.repeat(32),name:'最新版本'}],total:2}})
    if(path.endsWith(`/datasets/${datasetId}`)) return route.fulfill({json:source})
    if(path.endsWith('/imports')) return route.fulfill({json:[]})
    if(path.endsWith('/images')) return route.fulfill({json:{items:[],total:0}})
    if(path.endsWith('/preview')) {
      expect(url.searchParams.get('review_run')).toBe(runId)
      expect(route.request().postDataJSON().base_version_id).toBe(datasetId)
      if(url.searchParams.has('image_id')) {
        expect(url.searchParams.get('fingerprint')).toBe('f'.repeat(64))
        return route.fulfill({json:{detail:{before,after:{...before,objects:[{...before.objects[0],x:0.4}]}}}})
      }
      return route.fulfill({json:{report,fingerprint:'f'.repeat(64), review_images:items}})
    }
    if(path.endsWith('/original')) return route.fulfill({body:svg,contentType:'image/svg+xml'})
    return route.fulfill({status:404,json:{message:'未匹配请求'}})
  })
  await page.goto(`/projects/${projectId}/validation?view=reviews&run=${runId}`)
  await page.getByRole('button',{name:'创建迭代版本',exact:true}).click()
  const dialog=page.getByRole('dialog',{name:'创建迭代版本'})
  await expect(dialog).toContainText('本次复核 3 张，其中 1 张标注变化')
  await expect(dialog).toContainText(source.name)
  await dialog.getByRole('button',{name:'其他工作区改动'}).click()
  await expect(dialog.getByRole('button',{name:'对照 样本-4.png'})).toContainText('训练集')
  await dialog.getByRole('button',{name:'本次复核图片'}).click()
  await dialog.getByRole('button',{name:'对照 样本-1.png'}).click()
  await expect(dialog).toContainText('位置调整 1 个框')
  await expect(dialog.locator('figure [data-box-id]')).toHaveCount(2)
  await page.setViewportSize({width:1440,height:1000})
  await page.screenshot({path:'var/verification/review-iteration-detail.png'})
  await dialog.getByRole('button',{name:'返回列表'}).click()
  await page.screenshot({path:'var/verification/review-iteration-list.png'})
  await dialog.getByLabel('版本名称',{exact:true}).fill(revised.name)
  await dialog.getByRole('button',{name:'创建版本',exact:true}).click()
  await expect(dialog).toHaveCount(0)
  await expect(page.getByRole('link',{name:'用于训练'})).toHaveAttribute('href',`/projects/${projectId}/training?dataset=${revised.id}`)
  expect(errors).toEqual([])
})

test('create validation, preserve retry key, filter issues and inspect overlays', async ({ page }) => {
  const errors: string[] = [], ids: string[] = [], queries: string[] = []
  page.on('pageerror', error => errors.push(error.message))
  let run: ValidationRun | null = null
  await page.route('**/api/**', async route => {
    const url = new URL(route.request().url()), path = url.pathname
    if (path === `/api/projects/${projectId}`) return route.fulfill({ json: project })
    if (path.endsWith('/inference/environment')) return route.fulfill({ json: { installed: true, reachable: true, engine_version: 'test', message: '' } })
    if (path.endsWith('/models')) return route.fulfill({ json: { items: [model], total: 1, page: 1, page_size: 20 } })
    if (path.endsWith('/datasets')) return route.fulfill({ json: { items: [dataset], total: 1, page: 1, page_size: 20 } })
    if (path.endsWith('/original') || path.endsWith('/thumbnail')) return route.fulfill({ body: svg, contentType: 'image/svg+xml' })
    if (path.endsWith(`/images/${imageId}`)) return route.fulfill({ json: detail })
    if (path.endsWith('/images')) { queries.push(url.search); return route.fulfill({ json: { items: [{ image_id: imageId, filename: detail.filename, tp: 1, fp: 1, fn: 1, limit_reached: false }], total: 1, page: 1, page_size: 24 } }) }
    if (path.endsWith(`/validations/${runId}`)) return route.fulfill({ json: run })
    if (path.endsWith('/validations')) {
      if (route.request().method() === 'POST') {
        const body = route.request().postDataJSON(); ids.push(body.request_id)
        if (ids.length === 1) return route.fulfill({ status: 503, json: { message: '暂时无法连接，请重试' } })
        run = { ...record, name: body.name, options: body }
        return route.fulfill({ json: run, status: 201 })
      }
      return route.fulfill({ json: { items: run ? [run] : [], total: run ? 1 : 0, page: 1, page_size: 20 } })
    }
    return route.fulfill({ status: 404, json: { message: '未匹配请求' } })
  })
  await page.goto(`/projects/${projectId}/validation?model=${modelId}`)
  const dialog = page.getByRole('dialog', { name: '创建模型验证' })
  await expect(dialog).toContainText('本次共 200 张图片')
  await expect(dialog.getByRole('textbox', { name: '输入尺寸', exact: true })).toHaveValue('640')
  await dialog.getByRole('button', { name: '使用训练尺寸' }).click()
  await expect(dialog.getByRole('textbox', { name: '输入尺寸', exact: true })).toHaveValue('960')
  await dialog.getByRole('textbox', { name: '验证名称' }).fill(record.name)
  await dialog.getByRole('button', { name: '开始验证' }).click()
  await expect(dialog.getByRole('alert')).toContainText('暂时无法连接')
  await dialog.getByRole('button', { name: '开始验证' }).click()
  await expect(dialog).toHaveCount(0)
  expect(ids[0]).toBe(ids[1])
  expect(run!.options.image_size).toBe(960)
  await expect(page.locator('.validation-metrics')).toContainText('90.0%')
  await page.getByLabel('结果筛选', { exact: true }).click()
  await page.getByText('有漏检', { exact: true }).click()
  await expect.poll(() => queries.at(-1)).toContain('kind=false_negative')
  await page.getByRole('button', { name: `查看 ${detail.filename}` }).click()
  const viewer = page.getByRole('dialog', { name: '检测结果对照' })
  await expect(viewer.locator('g[data-status="fn"]')).toHaveCount(1)
  await expect(viewer.locator('g[data-status="fp"]')).toHaveCount(1)
  await viewer.getByRole('checkbox', { name: '人工标注', exact: true }).uncheck()
  await expect(viewer.locator('g[data-layer="truth"]')).toHaveCount(0)
  await viewer.getByRole('checkbox', { name: '人工标注', exact: true }).check()
  await viewer.getByRole('checkbox', { name: '只看问题框' }).check()
  await expect(viewer.locator('g[data-status="tp"]')).toHaveCount(0)
  await page.setViewportSize({ width: 1440, height: 1000 })
  await page.screenshot({ path: 'var/verification/validation-image.png' })
  await page.keyboard.press('Escape')
  await expect(viewer).toHaveCount(0)
  await page.setViewportSize({ width: 1366, height: 900 })
  // Portalled selectors reposition on the next animation frame after a resize.
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  await page.screenshot({ path: 'var/verification/validation-workspace.png', fullPage: true })
  expect(errors).toEqual([])
})

test('partial result is labelled, cancel is durable and retry creates a fresh request', async ({ page }) => {
  let run = { ...record, state: 'running', completed: 2 }
  await page.route('**/api/**', route => {
    const path = new URL(route.request().url()).pathname
    if (path === `/api/projects/${projectId}`) return route.fulfill({ json: project })
    if (path.endsWith('/inference/environment')) return route.fulfill({ json: { installed: true, reachable: true } })
    if (path.endsWith('/models')) return route.fulfill({ json: { items: [model], total: 1 } })
    if (path.endsWith('/datasets')) return route.fulfill({ json: { items: [dataset], total: 1 } })
    if (path.endsWith('/cancel')) { run = { ...run, state: 'cancelled', cancel_requested: true }; return route.fulfill({ json: run }) }
    if (path.endsWith(`/validations/${runId}`)) return route.fulfill({ json: run })
    if (path.endsWith('/validations')) return route.fulfill({ json: { items: [run], total: 1 } })
    return route.fulfill({ json: { items: [], total: 0 } })
  })
  await page.goto(`/projects/${projectId}/validation`)
  await expect(page.locator('.validation-detail')).toContainText('不能作为最终结论')
  await page.getByRole('button', { name: '取消验证', exact: true }).click()
  await expect(page.locator('.validation-detail')).toContainText('已取消')
  await page.getByRole('button', { name: '重新创建验证' }).click()
  const dialog = page.getByRole('dialog', { name: '创建模型验证' })
  await expect(dialog.getByRole('textbox', { name: '验证名称' })).toHaveValue(`${record.name} 重试`)
  await dialog.getByLabel('验证范围', { exact: true }).click()
  await page.getByText('测试集 · 最终验收', { exact: true }).click()
  await expect(dialog).toContainText('所选划分没有图片')
  await expect(dialog.getByRole('button', { name: '开始验证' })).toBeDisabled()
})

test('compare eligible models, synchronized overlays and create under identical conditions', async ({ page }) => {
  const baselineId = '88888888888888888888888888888888', olderModelId = '99999999999999999999999999999999'
  const baseline: ValidationRun = { ...record, id: baselineId, model_id: olderModelId, name: '旧模型基准', context: { ...record.context, model_name: 'V1 阀体检测' }, report: { ...record.report, precision: 0.8, recall: 0.7, fp: 5, fn: 6, categories: [{ ...category, ...metrics, fp: 5, fn: 6 }] } }
  const current: ValidationRun = { ...record, options: { ...record.options, dataset_id: '33333333-3333-3333-3333-333333333333' } }
  let created: ValidationRun | null = null
  let submitted: Record<string, unknown> | null = null
  const errors: string[] = []; page.on('pageerror', error => errors.push(error.message))
  await page.route('**/api/**', route => {
    const url = new URL(route.request().url()), path = url.pathname
    if (path === `/api/projects/${projectId}`) return route.fulfill({ json: project })
    if (path.endsWith('/inference/environment')) return route.fulfill({ json: { installed: true, reachable: true } })
    if (path.endsWith('/models')) return route.fulfill({ json: { items: [model, { ...model, id: olderModelId, name: baseline.context.model_name }], total: 2 } })
    if (path.endsWith('/datasets')) return route.fulfill({ json: { items: [dataset], total: 1 } })
    if (path.endsWith('/comparison-candidates')) return route.fulfill({ json: { items: [{ ...baseline, reason: '' }, { ...baseline, id: 'a'.repeat(32), name: '其他阈值', reason: '置信度阈值不同，请统一条件后重新验证' }], total: 2 } })
    if (path.endsWith('/comparison')) return route.fulfill({ json: { candidate: current, baseline, changes: { total: 200, fewer: 20, more: 5, equal: 175, limited: 0 }, warnings: [], images: { items: [{ image_id: imageId, filename: detail.filename, baseline: { tp: 1, fp: 2, fn: 1 }, candidate: { tp: 1, fp: 1, fn: 1 } }], total: 1, page: 1, page_size: 24 } } })
    if (path.endsWith('/original') || path.endsWith('/thumbnail')) return route.fulfill({ body: svg, contentType: 'image/svg+xml' })
    if (path.endsWith(`/images/${imageId}`)) return route.fulfill({ json: detail })
    if (path.endsWith('/images')) return route.fulfill({ json: { items: [], total: 0 } })
    if (path.endsWith(`/validations/${runId}`)) return route.fulfill({ json: current })
    if (path.endsWith('/validations/new-run')) return route.fulfill({ json: created })
    if (path.endsWith('/validations')) {
      if (route.request().method() === 'POST') {
        submitted = route.request().postDataJSON()
        created = { ...current, id: 'new-run', state: 'queued', completed: 0 }
        return route.fulfill({ json: created, status: 201 })
      }
      return route.fulfill({ json: { items: created ? [created, current, baseline] : [current, baseline], total: created ? 3 : 2 } })
    }
    return route.fulfill({ status: 404, json: { message: '未匹配请求' } })
  })
  await page.goto(`/projects/${projectId}/validation`)
  await page.getByRole('button', { name: '对比模型', exact: true }).click()
  const comparison = page.getByRole('dialog', { name: '模型版本对比', exact: true })
  await expect(comparison.locator('.comparison-metrics')).toContainText('+10.0 个百分点')
  await expect(comparison).toContainText('误检漏检均未增加且有改善 20 张')
  const scoped = page.waitForRequest(request => {
    const url = new URL(request.url())
    return url.pathname.endsWith('/comparison') && url.searchParams.get('category') === categoryId && url.searchParams.get('change') === 'fp_less'
  })
  await comparison.getByRole('button', { name: /误检减少，查看图片/ }).click()
  await scoped
  await expect(comparison.getByRole('heading', { name: /同图检查.*误检减少/ })).toBeVisible()
  await comparison.getByRole('button', { name: `对比 ${detail.filename}` }).click()
  const viewer = page.getByRole('dialog', { name: '同图模型对比', exact: true })
  await expect(viewer.locator('svg[role="img"]')).toHaveCount(2)
  await viewer.locator('.validation-viewport').first().hover()
  await page.mouse.wheel(0, -200)
  await expect.poll(async () => viewer.locator('svg[role="img"]').first().getAttribute('style')).toContain('1.1')
  expect(await viewer.locator('svg[role="img"]').first().getAttribute('style')).toBe(await viewer.locator('svg[role="img"]').last().getAttribute('style'))
  await page.setViewportSize({ width: 1440, height: 1000 })
  await page.screenshot({ path: 'var/verification/comparison-image.png' })
  await page.keyboard.press('Escape')
  await expect(viewer).toHaveCount(0)
  await expect(comparison.getByRole('heading', { name: /同图检查.*误检减少/ })).toBeVisible()
  await comparison.getByRole('button', { name: '同条件验证其他模型' }).click()
  const create = page.getByRole('dialog', { name: '创建模型验证' })
  await expect(create).toContainText('相同的数据、阈值和输入尺寸')
  await expect(create).toContainText('本次共 200 张图片')
  await expect(create.getByRole('textbox', { name: '置信度阈值' })).toBeDisabled()
  await expect(create.getByRole('textbox', { name: '输入尺寸' })).toBeDisabled()
  await expect(create).toContainText('本次对比保持原验证尺寸')
  await expect(create.getByRole('button', { name: '使用训练尺寸' })).toHaveCount(0)
  await create.getByRole('button', { name: '开始验证' }).click()
  await expect(create).toHaveCount(0)
  expect(submitted).toMatchObject({ model_id: olderModelId, dataset_id: datasetId, confidence: record.options.confidence, match_iou: record.options.match_iou, image_size: record.options.image_size, split: 'val' })
  expect(errors).toEqual([])
})

test('track confirmed samples, inspect a remaining error and reuse its review source', async ({
  page,
}) => {
  const source = { ...record, id: '8'.repeat(32), model_id: '9'.repeat(32), name: '首轮复核来源' }
  const item = {
    image_id: imageId,
    filename: detail.filename,
    outcome: 'mixed',
    baseline: { tp: 1, fp: 2, fn: 0 },
    candidate: { tp: 1, fp: 0, fn: 1 },
  }
  let first = true
  await page.route('**/api/**', (route) => {
    const url = new URL(route.request().url()),
      path = url.pathname
    if (path === `/api/projects/${projectId}`) return route.fulfill({ json: project })
    if (path.endsWith('/comparison-candidates'))
      return route.fulfill({ json: { items: [{ ...source, reason: '' }], total: 1 } })
    if (path.endsWith('/comparison'))
      return route.fulfill({
        json: {
          candidate: record,
          baseline: source,
          changes: { total: 2, fewer: 1, equal: 0, more: 0, tradeoff: 1 },
          warnings: [],
          images: { items: [], total: 0 },
        },
      })
    if (path.endsWith('/review-comparison')) {
      expect(url.searchParams.get('baseline')).toBe(source.id)
      if (first) {
        first = false
        return route.fulfill({ status: 503, json: { message: '暂时读取失败' } })
      }
      const kind = url.searchParams.get('kind')
      const items =
        kind === 'equal'
          ? []
          : kind === 'all'
            ? [
                {
                  ...item,
                  image_id: 'a'.repeat(32),
                  filename: '已改善.png',
                  outcome: 'clear',
                  candidate: { tp: 2, fp: 0, fn: 0 },
                },
                item,
              ]
            : [item]
      return route.fulfill({
        json: {
          sources: [{ id: source.id, name: source.name }],
          counts: { clear: 1, improved: 0, equal: 0, worse: 0, mixed: 1 },
          excluded: 1,
          images: { items, total: items.length, page: 1, page_size: 24 },
        },
      })
    }
    if (path.endsWith('/reviews')) {
      expect(url.searchParams.get('status')).toBe('confirmed')
      expect(url.searchParams.get('run_id')).toBe(source.id)
      return route.fulfill({
        json: { items: [], total: 0, counts: { pending: 0, confirmed: 0, corrected: 0 } },
      })
    }
    if (path.endsWith(`/validations/${source.id}`)) return route.fulfill({ json: source })
    if (path.endsWith(`/validations/${runId}`)) return route.fulfill({ json: record })
    if (path.endsWith('/validations'))
      return route.fulfill({ json: { items: [record, source], total: 2 } })
    if (path.endsWith('/inference/environment'))
      return route.fulfill({ json: { installed: true, reachable: true } })
    if (path.endsWith('/datasets')) return route.fulfill({ json: { items: [dataset], total: 1 } })
    if (path.endsWith('/models')) return route.fulfill({ json: { items: [model], total: 1 } })
    if (path.endsWith('/original') || path.endsWith('/thumbnail'))
      return route.fulfill({ body: svg, contentType: 'image/svg+xml' })
    if (path.endsWith(`/images/${imageId}`)) return route.fulfill({ json: detail })
    if (path.endsWith('/images')) return route.fulfill({ json: { items: [], total: 0 } })
    return route.fulfill({ status: 404, json: { message: '未匹配请求' } })
  })
  await page.goto(`/projects/${projectId}/validation`)
  await page.getByRole('button', { name: '对比模型', exact: true }).click()
  await page.getByRole('button', { name: '标注无误样本', exact: true }).click()
  const panel = page.getByRole('region', { name: '标注无误样本对比' })
  await panel.getByRole('button', { name: '重新加载' }).click()
  await expect(panel).toContainText('可对比 2 张')
  await expect(panel).toContainText('另有 1 张')
  await panel.getByLabel('复核样本变化筛选').click()
  await page.getByText('仍有误检或漏检', { exact: true }).click()
  await expect(panel.getByRole('button', { name: /并排查看/ })).toHaveCount(1)
  await panel.getByRole('button', { name: `并排查看 ${detail.filename}` }).click()
  const viewer = page.getByRole('dialog', { name: '同图模型对比' })
  await expect(viewer.locator('svg[role="img"]')).toHaveCount(2)
  await page.keyboard.press('Escape')
  await expect(panel.getByLabel('复核样本变化筛选')).toContainText('仍有误检或漏检')
  await panel.getByLabel('复核样本变化筛选').click()
  await page.getByText('数量持平', { exact: true }).click()
  await expect(panel).toContainText('该筛选下没有图片')
  await panel.getByRole('link', { name: source.name }).click()
  await expect(page.getByLabel('复核状态筛选')).toContainText('标注无误')
  await page.getByRole('button', { name: '同条件验证其他模型' }).click()
  const create = page.getByRole('dialog', { name: '创建模型验证' })
  await expect(create).toContainText(source.name)
  await expect(create.getByRole('textbox', { name: '置信度阈值' })).toBeDisabled()
})

test('inspect newly failing images and keep their baseline through review', async ({ page }) => {
  const baseline = { ...record, id: '8'.repeat(32), model_id: '9'.repeat(32), name: '上轮验证' }
  const card = {
    image_id: imageId,
    filename: detail.filename,
    baseline: { tp: 2, fp: 0, fn: 0 },
    candidate: { tp: 1, fp: 1, fn: 1 },
  }
  const reviewed = {
    id: imageId,
    filename: detail.filename,
    project_id: projectId,
    width: 800,
    height: 500,
    review: {
      run_id: runId,
      run_name: record.name,
      model_name: model.name,
      dataset_name: dataset.name,
      status: 'pending',
      stale: false,
      version: 1,
      annotation_revision: 1,
      source_revision: 1,
      fp: 1,
      fn: 1,
      note: '',
    },
  }
  let writes = 0
  await page.route('**/api/**', (route) => {
    const url = new URL(route.request().url()),
      path = url.pathname
    if (path === `/api/projects/${projectId}`) return route.fulfill({ json: project })
    if (path.endsWith('/validations'))
      return route.fulfill({ json: { items: [record, baseline], total: 2 } })
    if (path.endsWith(`/validations/${runId}`)) return route.fulfill({ json: record })
    if (path.endsWith('/comparison-candidates'))
      return route.fulfill({ json: { items: [{ ...baseline, reason: '' }], total: 1 } })
    if (path.endsWith('/comparison')) {
      expect(url.searchParams.get('baseline')).toBe(baseline.id)
      const items = url.searchParams.get('kind') === 'new_issues' ? [card] : []
      return route.fulfill({
        json: {
          candidate: record,
          baseline,
          warnings: [],
          changes: { total: 2, new_issues: 1, more: 1, fewer: 1, equal: 0 },
          images: { items, total: items.length },
        },
      })
    }
    if (path.endsWith('/new-issue-reviews')) {
      expect(path).toContain(`/validations/${runId}/`)
      expect(route.request().method()).toBe('POST')
      expect(url.searchParams.get('baseline')).toBe(baseline.id)
      if (++writes === 1) return route.fulfill({ status: 503, json: { message: '暂时无法加入' } })
      return route.fulfill({ json: { added: 0, existing: 1, trashed: 0, total: 1 } })
    }
    if (path.endsWith('/reviews')) {
      expect(url.searchParams.get('new_issues_baseline')).toBe(baseline.id)
      expect(url.searchParams.get('run_id')).toBe(runId)
      return route.fulfill({
        json: {
          items: [reviewed],
          page: 1,
          total: 1,
          page_size: 48,
          counts: { total: 1, pending: 1, confirmed: 0, corrected: 0, resolved: 0 },
          new_issues_baseline_name: baseline.name,
        },
      })
    }
    if (path.endsWith(`/reviews/${runId}/${imageId}`)) return route.fulfill({ json: reviewed })
    if (path.endsWith('/annotation'))
      return route.fulfill({
        json: { task: 'detect', revision: 1, state: 'empty', objects: [], updated_at: timestamp },
      })
    if (path.endsWith('/categories')) return route.fulfill({ json: [category] })
    if (path.endsWith('/quality'))
      return route.fulfill({
        json: {
          total: 1,
          states: { empty: 1, draft: 0, completed: 0, unannotated: 0 },
          categories: [],
        },
      })
    if (path.endsWith('/original') || path.endsWith('/thumbnail'))
      return route.fulfill({ body: svg, contentType: 'image/svg+xml' })
    if (path.endsWith(`/images/${imageId}`)) return route.fulfill({ json: detail })
    if (path.endsWith('/images')) return route.fulfill({ json: { items: [], total: 0 } })
    return route.fulfill({ status: 404, json: { message: '未匹配请求' } })
  })
  await page.goto(`/projects/${projectId}/validation`)
  await page.getByRole('button', { name: '对比模型', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '模型版本对比', exact: true })
  await dialog.getByRole('button', { name: /新增问题图片.*1/ }).click()
  await dialog.getByRole('button', { name: `对比 ${detail.filename}` }).click()
  await expect(
    page.getByRole('dialog', { name: '同图模型对比' }).locator('svg[role="img"]'),
  ).toHaveCount(2)
  await page.keyboard.press('Escape')
  const enqueue = dialog.getByRole('button', { name: '将 1 张加入复核' })
  await enqueue.click()
  await expect(dialog.getByRole('alert')).toContainText('暂时无法加入')
  await enqueue.click()
  await expect(dialog.getByRole('status')).toContainText('已在复核队列 1 张')
  await dialog.getByRole('link', { name: '查看新增问题复核' }).click()
  await expect(page.locator('.reviews-panel')).toContainText(baseline.name)
  const focused = page.waitForRequest((req) => {
    const u = new URL(req.url())
    return (
      u.pathname.endsWith('/reviews') &&
      u.searchParams.get('focus') === imageId &&
      u.searchParams.get('new_issues_baseline') === baseline.id
    )
  })
  await page.getByRole('link', { name: '打开复核' }).click()
  await focused
  await expect(page.getByRole('heading', { name: '新增问题图片' })).toBeVisible()
  await page.getByRole('button', { name: '返回问题复核' }).click()
  await expect(page.getByRole('link', { name: '打开复核' })).toBeFocused()
  expect(writes).toBe(2)
})

test('enqueue problems, review frozen source, save corrections and retry review submission', async ({ page }) => {
  const errors: string[] = []; page.on('pageerror', error => errors.push(error.message))
  const annotationBox = { id: 'a'.repeat(32), category_id: categoryId, kind: 'bbox', x: 0.15, y: 0.2, width: 0.25, height: 0.45 }
  const secondClass = '9'.repeat(32)
  const missed = detail.truth[1]!, extra = detail.predictions[1]!
  const reviewDetail = { ...detail, truth:[...detail.truth,{...missed,id:'missed-2',x:0.1},{...missed,id:'missed-3',x:0.3},{...missed,id:'other-missed',category_id:secondClass}], predictions:[...detail.predictions,{...extra,id:'other-extra',category_id:secondClass}] }
  let annotation = { task: 'detect', revision: 1, state: 'completed', objects: [annotationBox], updated_at: timestamp }
  let item = { id: imageId, project_id: projectId, filename: detail.filename, width: 800, height: 500, batch_id: 'b'.repeat(32), size_bytes: 100, created_at: timestamp, annotation_state: 'completed', review: { run_id: runId, run_name: record.name, model_name: model.name, dataset_name: dataset.name, status: 'pending', stale: false, version: 1, annotation_revision: 1, source_revision: 1, note: '', fp: 1, fn: 1, updated_at: timestamp } }
  let enqueued = false, reviewWrites = 0
  const reviewRequests: Record<string, unknown>[] = []
  await page.route('**/api/**', route => {
    const url = new URL(route.request().url()), path = url.pathname
    if (path === `/api/projects/${projectId}`) return route.fulfill({ json: project })
    if (path.endsWith('/categories')) return route.fulfill({ json: [{ ...category, project_id: projectId, created_at: timestamp }] })
    if (path.endsWith('/quality')) return route.fulfill({ json: { total: 1, states: { completed: 1, draft: 0, empty: 0, unannotated: 0 }, tiny_images: 0, categories: [] } })
    if (path.endsWith('/annotation')) {
      if (route.request().method() === 'PUT') {
        const input = route.request().postDataJSON()
        expect(input.revision).toBe(annotation.revision)
        annotation = { ...annotation, ...input, revision: annotation.revision + 1 }
      }
      return route.fulfill({ json: annotation })
    }
    if (path.endsWith(`/reviews/${runId}/${imageId}`)) {
      if (route.request().method() === 'PUT') {
        const input = route.request().postDataJSON(); reviewWrites++; reviewRequests.push(input)
        if (reviewWrites === 1) return route.fulfill({ status: 503, json: { message: '复核暂时无法保存，请重试' } })
        expect(input.annotation_revision).toBe(annotation.revision)
        item = { ...item, annotation_state: annotation.state, review: { ...item.review, status: input.status, note: input.note, version: item.review.version + 1, annotation_revision: annotation.revision } }
      }
      return route.fulfill({ json: item })
    }
    if (path.endsWith(`/validations/${runId}/reviews`)) {
      const body=route.request().postDataJSON()
      expect(body).toMatchObject({category:categoryId,kind:body.image_id ? 'false_positive':'false_negative',image_id:body.image_id ? imageId:null})
      enqueued = true
      return route.fulfill({ json: { added: 1, existing: 0, total: 1 } })
    }
    if (path.endsWith('/reviews')) return route.fulfill({ json: { items: enqueued ? [item] : [], total: enqueued ? 1 : 0, page: 1, page_size: 48, counts: { total: enqueued ? 1 : 0, pending: enqueued && item.review.status === 'pending' ? 1 : 0, resolved: item.review.status !== 'pending' ? 1 : 0, corrected:Number(item.review.status==='corrected'),confirmed:Number(item.review.status==='confirmed') } } })
    if (path.endsWith('/original') || path.endsWith('/thumbnail')) return route.fulfill({ body: svg, contentType: 'image/svg+xml' })
    if (path.endsWith(`/validations/${runId}/images/${imageId}`)) return route.fulfill({ json: reviewDetail })
    if (path.endsWith('/images')) return route.fulfill({ json: { items: [{ image_id: imageId, filename: detail.filename, tp: 1, fp: 2, fn: 4, category_counts:{tp:1,fp:1,fn:3},limit_reached: false }], total: 1, page: 1, page_size: 24 } })
    if (path.endsWith(`/validations/${runId}`)) return route.fulfill({ json: record })
    if (path.endsWith('/validations')) return route.fulfill({ json: { items: [record], total: 1, page: 1, page_size: 20 } })
    return route.fulfill({ status: 404, json: { message: '未匹配请求' } })
  })
  await page.goto(`/projects/${projectId}/validation`)
  const categoryRequest = page.waitForRequest(req=>{
    const url=new URL(req.url())
    return url.pathname.endsWith('/images') && url.searchParams.get('category')===categoryId && url.searchParams.get('kind')==='false_negative' && url.searchParams.get('page')==='1'
  })
  await page.getByRole('button',{name:'查看阀体的漏检图片'}).click()
  await categoryRequest
  const results=page.getByRole('region',{name:'逐图检查'})
  await expect(results).toContainText('漏检 3 个目标，涉及 1 张图片')
  await expect(results.getByRole('button',{name:`查看 ${detail.filename}`})).toContainText('漏检 3')
  await results.getByRole('button',{name:`查看 ${detail.filename}`}).click()
  const focusedImage=page.getByRole('dialog',{name:'检测结果对照'})
  await expect(focusedImage.locator('g[data-status="fn"]')).toHaveCount(3)
  await expect(focusedImage.locator('g[data-status="fp"]')).toHaveCount(0)
  await focusedImage.getByRole('checkbox',{name:'只看漏检框'}).uncheck()
  await expect(focusedImage.locator('g[data-status="fp"]')).toHaveCount(1)
  await page.keyboard.press('Escape')
  await page.getByRole('button', { name: '将筛选问题加入复核' }).click()
  const enqueue = page.getByRole('dialog', { name: '加入问题复核' })
  await expect(enqueue).toContainText('1 张问题图片')
  await expect(enqueue).toContainText('阀体 · 漏检')
  await enqueue.getByRole('button', { name: '加入复核列表' }).click()
  await expect(enqueue).toHaveCount(0)
  await page.getByRole('link', { name: '查看本次复核列表' }).click()
  await page.getByLabel('复核状态筛选').click()
  await page.getByText('全部复核记录', { exact:true }).click()
  await page.getByRole('link', { name: '打开复核', exact: true }).click()
  const review = page.getByRole('region', { name: '问题复核操作' })
  await expect(review).toContainText('原验证：误检 1 · 漏检 1')
  await expect(page.locator('.canvas-message')).toHaveCount(0)
  await review.getByRole('button', { name: '查看原验证画面' }).click()
  const source = page.getByRole('dialog', { name: '检测结果对照' })
  await expect(source.locator('g[data-status="fn"]')).toHaveCount(4)
  await page.keyboard.press('Escape')
  await review.getByRole('textbox', { name: '复核备注' }).fill('原标注正确，模型重复检测')
  await review.getByRole('button', { name: '标注无误', exact: true }).click()
  await expect(review.getByRole('alert')).toContainText('复核暂时无法保存')
  await review.getByRole('button', { name: '标注无误', exact: true }).click()
  await expect(review.getByRole('status')).toContainText('复核结果已保存')
  expect(reviewRequests[0]).toEqual(reviewRequests[1])
  const bounds = (await page.locator('.annotation-canvas image').boundingBox())!
  await page.getByRole('button', { name: '画框工具', exact: true }).click()
  await page.mouse.move(bounds.x + bounds.width * 0.55, bounds.y + bounds.height * 0.4)
  await page.mouse.down(); await page.mouse.move(bounds.x + bounds.width * 0.7, bounds.y + bounds.height * 0.7, { steps: 5 }); await page.mouse.up()
  await expect(page.locator('.annotation-object')).toHaveCount(2)
  await review.getByRole('textbox', { name: '复核备注' }).fill('补充遗漏的人工标注')
  await review.getByRole('button', { name: '标注已修正', exact: true }).click()
  await expect(review.getByRole('status')).toContainText('复核结果已保存')
  expect(item.review.status).toBe('corrected')
  expect(annotation.state).toBe('completed')
  expect(annotation.objects).toHaveLength(2)
  await page.setViewportSize({ width: 1440, height: 1000 })
  await page.screenshot({ path: 'var/verification/annotation-review.png', fullPage: true })
  await page.getByRole('button', { name: '返回问题复核' }).click()
  await expect(page.locator('.reviews-panel')).toContainText('标注已修正 1 张')
  await expect(page.getByLabel('复核状态筛选')).toContainText('全部复核记录')
  await expect(page.getByRole('link', { name: '打开复核', exact: true })).toBeFocused()
  await page.getByRole('link', { name:'验证记录', exact:true }).click()
  await page.getByRole('button',{name:'查看阀体的误检图片'}).click()
  const card=page.getByRole('button',{name:`查看 ${detail.filename}`,exact:true})
  await card.click()
  await page.getByRole('button',{name:'将此图加入复核'}).click()
  await page.getByRole('button',{name:'加入复核列表',exact:true}).click()
  await page.getByRole('link',{name:'打开标注复核'}).click()
  await page.getByRole('button',{name:'返回验证结果'}).click()
  await expect(page.getByLabel('结果筛选',{exact:true})).toContainText('有误检')
  await expect(page.getByRole('button',{name:'查看阀体的误检图片'})).toHaveAttribute('aria-pressed','true')
  await expect(card).toBeFocused()
  expect(errors).toEqual([])
})


test('pin project baseline, preserve locked settings and report concurrent replacement', async ({ page }) => {
  let baseline: ValidationRun | null = null
  let reject = false
  let submitted: Record<string, unknown> = {}
  const secondModel = { ...model, id: '9'.repeat(32), name: '候选模型' }
  await page.route('**/api/**', route => {
    const path = new URL(route.request().url()).pathname
    if (path === `/api/projects/${projectId}`) return route.fulfill({ json: project })
    if (path.endsWith('/validation-baseline')) {
      if (route.request().method() === 'PUT') {
        if (reject) return route.fulfill({ status: 409, json: { message: '项目基准已被其他页面修改，请刷新后重试' } })
        expect(route.request().postDataJSON().expected_run_id).toBeNull()
        baseline = record
      }
      return route.fulfill({ json: { run: baseline } })
    }
    if (path.endsWith(`/validations/${runId}`)) return route.fulfill({ json: record })
    if (path.endsWith('/validations')) {
      if (route.request().method() === 'POST') { submitted = route.request().postDataJSON(); return route.fulfill({ json: { ...record, options: submitted } }) }
      return route.fulfill({ json: { items: [record], total: 1 } })
    }
    if (path.endsWith('/models')) return route.fulfill({ json: { items: [model, secondModel], total: 2 } })
    if (path.endsWith('/datasets')) return route.fulfill({ json: { items: [dataset], total: 1 } })
    if (path.endsWith('/inference/environment')) return route.fulfill({ json: { installed: true, reachable: true } })
    return route.fulfill({ json: { items: [], total: 0 } })
  })
  await page.goto(`/projects/${projectId}/validation`)
  reject = true
  await page.getByRole('button', { name: '设为项目基准' }).click()
  await expect(page.getByText('项目基准已被其他页面修改，请刷新后重试', { exact: false })).toBeVisible()
  reject = false
  await page.getByRole('button', { name: '设为项目基准' }).click()
  await expect(page.getByRole('button', { name: '当前项目基准' })).toBeDisabled()
  await page.reload()
  await page.getByRole('button', { name: '按基准验证模型' }).click()
  const dialog = page.getByRole('dialog', { name: '创建模型验证' })
  await expect(dialog.getByRole('textbox', { name: '输入尺寸', exact: true })).toBeDisabled()
  await dialog.getByRole('button', { name: '开始验证' }).click()
  await expect(dialog).toHaveCount(0)
  expect(submitted.comparison_base_id).toBe(runId)
  expect(submitted.dataset_id).toBe(datasetId)
  expect(submitted.confidence).toBe(0.25)
  expect(submitted.model_id).toBe(secondModel.id)
})
