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
  await page.getByRole('option',{name:'仍有误检或漏检',exact:true}).click()
  await expect(panel.getByRole('button', { name: /并排查看/ })).toHaveCount(1)
  await panel.getByRole('button', { name: `并排查看 ${detail.filename}` }).click()
  const viewer = page.getByRole('dialog', { name: '同图模型对比' })
  await expect(viewer.locator('svg[role="img"]')).toHaveCount(2)
  await page.keyboard.press('Escape')
  await expect(panel.getByLabel('复核样本变化筛选').locator('xpath=ancestor::*[contains(concat(" ",@class," ")," ant-select ")][1]')).toContainText(/仍有误检或漏检/)
  await panel.getByLabel('复核样本变化筛选').click()
  await page.getByRole('option',{name:'数量持平',exact:true}).click()
  await expect(panel).toContainText('该筛选下没有图片')
  await panel.getByRole('link', { name: source.name }).click()
  await expect(page.getByLabel('复核状态筛选').locator('xpath=ancestor::*[contains(concat(" ",@class," ")," ant-select ")][1]')).toContainText(/标注无误/)
  await page.getByRole('button', { name: '同条件验证其他模型' }).click()
  const create = page.getByRole('dialog', { name: '创建模型验证' })
  await expect(create).toContainText(source.name)
  await expect(create.getByRole('spinbutton', { name: '置信度阈值' })).toBeDisabled()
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
  await page.getByRole('button', { name: '更多验证操作' }).click()
  await page.getByRole('menuitem', { name: '设为项目基准' }).click()
  await expect(page.getByText('项目基准已被其他页面修改，请刷新后重试', { exact: false })).toBeVisible()
  reject = false
  await page.getByRole('button', { name: '更多验证操作' }).click()
  await page.getByRole('menuitem', { name: '设为项目基准' }).click()
  await page.getByRole('button', {name:'更多验证操作'}).click()
  await expect(page.getByRole('menuitem', { name: '当前项目基准' })).toBeDisabled()
  await page.reload()
  await page.getByRole('button', { name: '按基准验证模型' }).click()
  const dialog = page.getByRole('dialog', { name: '创建模型验证' })
  await expect(dialog.getByRole('spinbutton', { name: '输入尺寸', exact: true })).toBeDisabled()
  await dialog.getByRole('button', { name: '开始验证' }).click()
  await expect(dialog).toHaveCount(0)
  expect(submitted.comparison_base_id).toBe(runId)
  expect(submitted.dataset_id).toBe(datasetId)
  expect(submitted.confidence).toBe(0.25)
  expect(submitted.model_id).toBe(secondModel.id)
})


