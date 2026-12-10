import { expect, test, type Locator, type Page } from '@playwright/test'
import { createHash } from 'node:crypto'
import type {
  Application,
  Definition,
  Device,
  Directory,
  Draft,
  Result,
  ReferenceSample,
  Template,
} from '../src/features/inspection/types'
import type { Kind, Point } from '../src/features/inspection/workflow'

const node = (page: Page, kind: Kind) => page.locator('[data-kind="' + kind + '"]')

async function center(element: Locator): Promise<Point> {
  await expect(element).toBeVisible()
  const box = await element.boundingBox()
  if (!box) throw Error('未找到画布元素')
  return { x: box.x + box.width / 2, y: box.y + box.height / 2 }
}

async function drag(page: Page, from: Locator, to: Locator | Point) {
  const start = await center(from)
  const end = 'x' in to ? to : await center(to)
  await page.mouse.move(start.x, start.y)
  await page.mouse.down()
  await page.mouse.move(end.x, end.y, { steps: 12 })
  await page.mouse.up()
}

async function addConnected(page: Page, source: Locator, position: Point, label: string) {
  await drag(page, source.locator('.source'), position)
  await page.getByRole('menuitem', { name: label, exact: true }).click()
}

async function removeConnection(page: Page, source: Locator, target: Locator) {
  const id =
    (await source.getAttribute('data-node')) + ':' + (await target.getAttribute('data-node'))
  const edge = page.locator('[data-workflow-edge="' + id + '"]')
  const mid = await edge.evaluate((element: SVGPathElement) => {
    const p = element
      .getPointAtLength(element.getTotalLength() / 2)
      .matrixTransform(element.getScreenCTM()!)
    return { x: p.x, y: p.y }
  })
  await page.mouse.click(mid.x, mid.y)
  await page.getByRole('button', { name: '删除连线' }).click()
  await expect(edge).toHaveCount(0)
}



test('a video trial samples distinct frames and seeks back to the held evidence', async ({
  page,
}) => {
  const project = '1'.repeat(32),
    model = '2'.repeat(32)
  const content: string[] = []
  let resume!:()=>void
  const pause = new Promise<void>(resolve=>{resume=resolve})
  let kitId=''
  const lostResponses: string[] = []
  await page.route('**/api/**', async (route) => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith('/workflow-check')) return route.fulfill({ json: [] })
    if (path === '/api/inspection')
      return route.fulfill({
        json: {
          models: [
            {
              id: model,
              project_id: project,
              project_name: '录像验证',
              name: '已发布模型',
              classes: ['顶杆','滤尘网'],
              class_descriptions: {'顶杆':'测试零件'},
            },
          ],
          devices: [],
          templates: [],
        },
      })
    if (path.endsWith('/previews')) {
      const definition=route.request().postDataJSON().definition as Definition
      const kit=definition.workflow!.nodes.find(n=>n.kind==='kit')!
      expect(kit.parts).toEqual([{category:'顶杆',expected:2},{category:'滤尘网',expected:1}])
      kitId=kit.id
      return route.fulfill({ json: { request_id: 'trial', state: 'open', frame: 0 } })
    }
    const match = path.match(/\/frames\/(\d+)$/)
    if (match || path.endsWith('/finish')) {
      const frame = match ? Number(match[1]) : 4,
        passed = frame >= 2
      if (match && frame===2) {
        await pause
        lostResponses.push(createHash('sha256').update(route.request().postDataBuffer()!).digest('hex'))
        if (lostResponses.length <= 3) return route.fulfill({status:500,body:''})
      }
      if (match)
        content.push(createHash('sha256').update(route.request().postDataBuffer()!).digest('hex'))
      const result: Result = {
        request_id: 'trial',
        state: match ? 'open' : 'finished',
        version: 0,
        frame,
        passed: match ? null : false,
        items: [{ node_id:kitId,name: '零件齐套检查', passed:false, frame, observations: [
          {reason:'顶杆',actual:passed?2:1,expected:2,operator:'ge',passed},
          {reason:'滤尘网',actual:0,expected:1,operator:'ge',passed:false}
        ] }],
        boxes: frame===2?[{model_id:model,category:'顶杆',confidence:0.92,counted:true,x:0.2,y:0.2,width:0.2,height:0.2}]:[],
      }
      return route.fulfill({ json: result })
    }
    return route.fulfill({ json: { items: [], total: 0 } })
  })
  await page.goto('/projects/' + project + '/templates')
  await expect(page).toHaveURL(/\/inspection\/templates$/)
  await page.getByRole('button', { name: /错漏装检查/ }).click()
  await node(page,'kit').click()
  await page.getByRole('spinbutton',{name:'顶杆必需数量'}).fill('2')
  await page.getByRole('button', { name: '试运行' }).click()
  await page.locator('input[type=file]').setInputFiles('tests/fixtures/inspection-sample.webm')
  await page.getByLabel('试运行采样帧率').fill('4')
  const parts=page.getByRole('region',{name:'零件识别清单'})
  await expect(parts).toContainText('顶杆')
  await page.getByRole('button', { name: '运行检测' }).click()
  try {
    await expect(parts.getByText('NG',{exact:true})).toHaveCount(2)
    await expect(page.getByText('检测中 · 1 帧')).toBeVisible()
    await expect(page.getByRole('slider')).toHaveAttribute('aria-valuemax','1')
  } finally { resume() }
  await page.getByRole('button',{name:'继续检测'}).click()
  await expect(page.getByText('整件不合格 · 4 帧')).toBeVisible()
  expect(new Set(lostResponses).size).toBe(1)
  expect(new Set(content).size).toBe(4)
  await expect(parts).toContainText(/顶杆.*OK.*滤尘网.*NG/)
  const stage = await page.getByLabel('拖动画出检测区域').boundingBox()
  const list = await parts.boundingBox()
  expect(list!.x).toBeGreaterThan(stage!.x+stage!.width)
  await page.getByRole('dialog').screenshot({path:test.info().outputPath('连续检测.png')})
  await expect(page.locator('.trial-json')).toHaveCount(0)
  await page.getByText('返回结构',{exact:true}).click()
  await expect(page.locator('.trial-json')).toContainText('"state": "finished"')
  await page.getByText('返回结构',{exact:true}).click()
  await parts.getByRole('button', { name: '第 2 帧' }).click()
  await expect(page.getByLabel('查看已检测帧')).toHaveAttribute('aria-valuenow','0.25')
  await expect(page.getByText('0.25 秒')).toBeVisible()
  await expect(page.locator('.trial-box-label')).toHaveText('顶杆 · 测试零件')
})

test('engineer builds a held alternative rule, calibrates a camera, previews and publishes a separate application', async ({
  page,
}) => {
  const project = '1'.repeat(32),
    model = '2'.repeat(32),
    id = '3'.repeat(32),
    camera = '4'.repeat(32)
  const base = '/api/inspection'
  const directory: Directory = {
    models: [
      {
        id: model,
        project_id: project,
        project_name: '装配检查',
        name: '装配模型 v1',
        classes: ['spring', 'cover'],
      },
    ],
    templates: [{id:'legacy',revision:1,updated_at:'2026-12-07',definition:{
      name:'旧版单件检查',mode:'continuous',device_models:[],rules:[{name:'保持弹簧',match:'all',hold:true,
      conditions:[{model_id:model,confidence:0.25,reason:'弹簧',category:'spring',region:'',operator:'ge',expected:1}]}]}}],
    devices: [],
  }
  const errors: string[] = []
  let previewRegions: Record<string, unknown> = {},
    published = 0
  page.on('pageerror', (err) => errors.push(err.message))
  await page.route('**/api/**', async (route) => {
    const path = new URL(route.request().url()).pathname,
      method = route.request().method()
    if (path === base) return route.fulfill({ json: directory })
    if (path.endsWith('/workflow-check')) return route.fulfill({ json: [] })
    if (path === base + '/templates' && method === 'POST') {
      const body = route.request().postDataJSON() as { definition: Definition }
      const template: Template = {
        id: 't1',
        revision: 1,
        definition: body.definition,
        updated_at: '2026-12-07',
      }
      directory.templates.unshift(template)
      return route.fulfill({ json: { id: template.id, revision: 1 } })
    }
    if (path === base + '/devices') {
      const device: Device = {
        id,
        name: '装配一号机',
        seen: 0,
        online: false,
        report: {},
        device_inference: false,
        cameras: [],
        applications: [],
      }
      directory.devices.push(device)
      return route.fulfill({ json: { id, token: 'sample-only', rpc_url: 'grpc://127.0.0.1:45101' } })
    }
    if (path.endsWith('/cameras')) {
      directory.devices[0].cameras.push({ id: camera, name: '正面相机' })
      return route.fulfill({ json: { id: camera } })
    }
    if (path.endsWith('/apps')) {
      const draft = (route.request().postDataJSON() as { draft: Draft }).draft
      const app: Application = { id: 'a1', revision: 1, published: 0, has_releases: false, draft }
      directory.devices[0].applications.push(app)
      return route.fulfill({ json: { id: 'a1', revision: 1 } })
    }
    if (path.endsWith('/publish')) {
      published = 1
      directory.devices[0].applications[0].published = 1
      directory.devices[0].applications[0].has_releases = true
      return route.fulfill({ json: { published: 1 } })
    }
    if (path.endsWith('/withdraw')) {
      directory.devices[0].applications[0].published = 0
      return route.fulfill({ json: { published: 0 } })
    }
    if (path.endsWith('/previews')) {
      previewRegions = route.request().postDataJSON().regions
      return route.fulfill({ json: { request_id: 'r1', state: 'open', version: 0, frame: 0 } })
    }
    if (path.endsWith('/frames/1') || path.endsWith('/finish')) {
      const result: Result = {
        request_id: 'r1',
        version: 0,
        state: path.endsWith('/finish') ? 'finished' : 'open',
        frame: 1,
        passed: true,
        boxes: [],
        items: [
          {
            name: '弹簧已安装',
            passed: true,
            frame: 1,
            observations: [
              { reason: '端盖就位', passed: true, actual: 1, expected: 1, operator: 'ge' },
            ],
          },
        ],
      }
      return route.fulfill({ json: result })
    }
    return route.fulfill({ json: { items: [], total: 0, page: 1, page_size: 20 } })
  })
  await page.setViewportSize({ width: 1366, height: 768 })
  await page.goto('/inspection/templates')
  await page.getByRole('button', { name:'旧版单件检查',exact:true }).click()
  await node(page, 'detect').click()
  await expect(page.getByLabel('模型版本').locator('xpath=ancestor::*[contains(concat(" ",@class," ")," ant-select ")][1]')).toHaveText(
    '装配检查 / 装配模型 v1',
  )
  await page.getByLabel('模板名称').fill('装配 · 单面检查')
  const firstCount = node(page, 'count').first()
  const middle = await center(firstCount)
  await removeConnection(page, firstCount, node(page, 'hold'))
  await addConnected(
    page,
    node(page, 'detect'),
    { x: middle.x + 200, y: middle.y - 30 },
    '数量判断',
  )
  await page.getByLabel('节点名称').fill('端盖就位')
  await page.getByLabel('目标类别').click()
  await page.getByRole('option',{name:'cover',exact:true}).click()
  await page.getByLabel('区域名称').fill('安装区')
  const alternative = node(page, 'count').filter({ hasText: '端盖就位' })
  await addConnected(page, alternative, { x: middle.x + 200, y: middle.y + 84 }, '任一通过')
  await drag(page, firstCount.locator('.source'), node(page, 'any').locator('.target'))
  await drag(page, node(page, 'any').locator('.source'), node(page, 'hold').locator('.target'))
  await node(page, 'hold').click()
  await page.getByLabel('节点名称').fill('弹簧已安装')
  await page.getByRole('button', { name: '另存为新模板' }).click()
  await expect(page.getByText('装配 · 单面检查', { exact: true })).toBeVisible()
  expect(
    directory.templates[0].definition.workflow?.nodes
      .filter((n) => n.kind === 'count')
      .map((n) => n.category),
  ).toEqual(['spring', 'cover'])
  expect(directory.templates[0].definition.workflow?.edges).toHaveLength(7)
  await page.getByRole('button', {name:'装配 · 单面检查',exact:true}).click()
  await expect(page.locator('[data-workflow-edge]')).toHaveCount(7)
  for (const saved of directory.templates[0].definition.workflow!.nodes) {
    const rendered = page.locator('[data-node="'+saved.id+'"]')
    await expect(rendered).toHaveAttribute('transform','translate('+saved.x+','+saved.y+')')
    expect(await rendered.evaluate(el => {
      const body = el.querySelector('rect')!.getBoundingClientRect()
      return Array.from(el.querySelectorAll('text')).every(text=>{
        const box=text.getBoundingClientRect()
        return box.left>=body.left && box.right<=body.right+1 && box.top>=body.top && box.bottom<=body.bottom+1
      })
    })).toBe(true)
  }
  await page.getByRole('button',{name:'返回列表'}).click()
  await page.getByRole('link', { name: '设备管理', exact: true }).click()
  await page.getByRole('button', { name: '登记设备' }).click()
  await page.getByLabel('设备名称').fill('装配一号机')
  await page.getByRole('button', { name: '生成设备凭据' }).click()
  await expect(page.getByLabel('设备连接码', { exact: true })).toHaveValue(/^grpc:\/\/127\.0\.0\.1:45101\|[^|]+\|sample-only$/)
  await page.getByRole('button', { name: '完成', exact: true }).click()
  await page.getByRole('button', { name: '绑定摄像头' }).click()
  await page.getByLabel('摄像头名称').fill('正面相机')
  await page.getByLabel('设备端视频源').fill('0')
  await page.getByRole('dialog').getByRole('button', { name: '绑定摄像头' }).click()
  await page.getByRole('button', { name: '创建应用' }).click()
  await page
    .getByRole('dialog')
    .getByRole('button', { name: /装配 · 单面检查/ })
    .click()
  await page.getByLabel('应用名称').fill('弹簧检测')
  await page.getByRole('button', { name: '试运行' }).click()
  const encoded = await page.evaluate(() => {
    const c = document.createElement('canvas')
    c.width = 400
    c.height = 240
    const ctx = c.getContext('2d')!
    ctx.fillStyle = '#636c72'
    ctx.fillRect(0, 0, 400, 240)
    ctx.fillStyle = '#e4e7e8'
    ctx.fillRect(70, 45, 145, 95)
    return c.toDataURL('image/png').split(',')[1]
  })
  await page.locator('input[type=file]').setInputFiles({
    name: '机位样图.png',
    mimeType: 'image/png',
    buffer: Buffer.from(encoded, 'base64'),
  })
  const overlay = page.getByLabel('拖动画出检测区域')
  await overlay.scrollIntoViewIfNeeded()
  await overlay.hover()
  const b = await overlay.boundingBox()
  expect(b).not.toBeNull()
  if (!b) throw Error('预览区域缺失')
  await page.mouse.move(b.x + b.width * 0.1, b.y + b.height * 0.1)
  await page.mouse.down()
  await page.mouse.move(b.x + b.width * 0.7, b.y + b.height * 0.8, { steps: 8 })
  await page.mouse.up()
  await page.getByRole('button', { name: '运行检测' }).click()
  await expect(page.getByText('整件合格', { exact: false })).toBeVisible()
  await page.getByRole('button', { name: '关闭弹窗' }).click()
  expect(previewRegions['安装区']).toBeDefined()
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  await page.screenshot({ path: 'var/verification/inspection-editor-1366.png', fullPage: true })
  await page.setViewportSize({ width: 1920, height: 1080 })
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  await page.screenshot({ path: 'var/verification/inspection-editor.png', fullPage: true })
  await page.getByRole('button', { name: '保存草稿' }).click()
  await page.getByRole('button', { name: '发布', exact: true }).click()
  await page.getByRole('button', { name: '确认发布' }).click()
  await expect(page.getByText(/发布 v1/)).toBeVisible()
  expect(published).toBe(1)
  await page.getByRole('button', { name: '更多应用操作' }).click()
  await page.getByText('撤回发布', { exact: true }).click()
  await page.getByRole('button', { name: '确认撤回' }).click()
  await expect(page.getByText('已撤回', { exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: '检测结果', exact: true })).toBeVisible()
  expect(errors).toEqual([])
})

test('a label template keeps its reference separate from the trial and can be deployed without a model', async ({
  page,
}) => {
  const target: Device = {
    id: '5'.repeat(32),
    name: '贴标台',
    seen: 0,
    online: false,
    report: {},
    device_inference: false,
    cameras: [
      { id: '6'.repeat(32), name: '正面相机' },
      { id: '7'.repeat(32), name: '侧面相机' },
    ],
    applications: [],
  }
  const directory: Directory = {
    templates: [],
    models: [],
    devices: [{ ...target, id: '4'.repeat(32), name: '待绑定设备', cameras: [] }, target],
  }
  const files = await page.evaluate(() => {
    const canvas = document.createElement('canvas')
    canvas.width = 128
    canvas.height = 96
    const ctx = canvas.getContext('2d')!
    ctx.fillStyle = '#35414a'
    ctx.fillRect(0, 0, 128, 96)
    const blank = canvas.toDataURL().split(',')[1]
    ctx.fillStyle = 'white'
    ctx.fillRect(35, 24, 58, 42)
    ctx.fillStyle = '#154b75'
    ctx.fillRect(39, 30, 12, 22)
    const reference = canvas.toDataURL().split(',')[1]
    const crop = document.createElement('canvas')
    crop.width = crop.height = 64
    crop.getContext('2d')!.drawImage(canvas, 32, 18, 68, 54, 0, 0, 64, 64)
    return { blank, reference, thumbnail: crop.toDataURL().split(',')[1] }
  })
  let calibrated: ReferenceSample | undefined
  let previewDefinition: Definition | undefined
  let calibrationBytes: Buffer | null = null
  let trialBytes: Buffer | null = null
  const base = '/api/inspection'
  await page.route(/\/api\/inspection(?:\/|$)/, async (route) => {
    const req = route.request(),
      url = new URL(req.url()),
      path = url.pathname
    if (path === base) return route.fulfill({ json: directory })
    if (path.endsWith('/workflow-check')) return route.fulfill({ json: [] })
    if (path === base + '/reference-sample') {
      const [x, y, width, height] = ['x', 'y', 'width', 'height'].map((k) =>
        Number(url.searchParams.get(k)),
      )
      calibrationBytes = req.postDataBuffer()
      calibrated = {
        frame_width: 128,
        frame_height: 96,
        region: { x, y, width, height },
        thumbnail: files.thumbnail,
      }
      return route.fulfill({ json: calibrated })
    }
    if (path === base + '/previews') {
      previewDefinition = req.postDataJSON().definition as Definition
      return route.fulfill({ json: { request_id: 'label-preview', state: 'open', frame: 0 } })
    }
    if (path.endsWith('/frames/1')) {
      trialBytes = req.postDataBuffer()
      const result: Result = {
        request_id: 'label-preview',
        version: 0,
        frame: 1,
        state: 'finished',
        passed: false,
        items: [
          {
            name: '外观与位置',
            node_id: previewDefinition?.workflow?.nodes.find((n) => n.kind === 'reference')?.id,
            frame: 1,
            passed: false,
            observations: [
              {
                reason: '外观相似度',
                actual: 0,
                expected: 87,
                operator: 'ge',
                unit: '%',
                passed: false,
              },
            ],
          },
        ],
      }
      return route.fulfill({ json: result })
    }
    if (path === base + '/templates') {
      const definition = req.postDataJSON().definition as Definition
      directory.templates.push({ id: 'label-t', revision: 1, updated_at: '2026-12-07', definition })
      return route.fulfill({ status: 201, json: { id: 'label-t', revision: 1 } })
    }
    if (path === base + '/devices/' + target.id + '/apps') {
      const draft = req.postDataJSON().draft as Draft
      target.applications.push({
        id: 'label-a',
        revision: 1,
        published: 0,
        has_releases: false,
        draft,
      })
      return route.fulfill({ status: 201, json: { id: 'label-a', revision: 1 } })
    }
    return route.fulfill({ status: 404, json: { message: '未知的检测操作' } })
  })
  await page.goto('/inspection/templates')
  await page.getByRole('button', { name: /贴标检查/ }).click()
  await node(page, 'reference').click()
  await expect(page.getByLabel('模型版本')).toHaveCount(0)
  await page.getByLabel('模板名称').fill('纸盒正标')
  await page.getByLabel('最低相似度').fill('87')
  await page.getByRole('button', { name: '标定合格样图' }).click()
  const calibration = page.getByRole('dialog', {name:'基准标定'})
  await expect(calibration.getByText('选择或拖入合格样图')).toBeVisible()
  await expect(calibration.getByRole('button', {name:'完成标定'})).toBeDisabled()
  await page.getByLabel('选择合格样图').setInputFiles({
    name: '合格.png',
    mimeType: 'image/png',
    buffer: Buffer.from(files.reference, 'base64'),
  })
  const area = page.getByLabel('在合格样图上框选基准区域')
  await area.scrollIntoViewIfNeeded()
  const bounds = await area.boundingBox()
  if (!bounds) throw Error('缺少样图选区')
  await page.mouse.move(bounds.x + bounds.width * 0.25, bounds.y + bounds.height * 0.18)
  await page.mouse.down()
  await page.mouse.move(bounds.x + bounds.width * 0.78, bounds.y + bounds.height * 0.75, {
    steps: 6,
  })
  await page.mouse.up()
  await expect(calibration.getByLabel('选区预览').getByRole('img')).toBeVisible()
  await calibration.screenshot({path:test.info().outputPath('基准标定.png')})
  await page.getByRole('button', { name: '完成标定' }).click()
  await page.getByRole('button', {name:/重新标定基准样图/}).click()
  await expect(calibration.getByAltText('已保存的基准区域')).toBeVisible()
  await calibration.getByLabel('选择合格样图').setInputFiles({
    name: '替换.png', mimeType: 'image/png', buffer: Buffer.from(files.blank, 'base64'),
  })
  await expect(calibration.getByRole('button', {name:'完成标定'})).toBeDisabled()
  await calibration.getByRole('button', {name:'取消'}).click()
  await expect(page.getByRole('button', {name:/重新标定基准样图/})).toBeVisible()
  await page.getByRole('button', { name: '试运行' }).click()
  const run = page.getByRole('button', { name: '运行检测' })
  await expect(run).toBeDisabled()
  await page.getByLabel('选择待检样本').setInputFiles({
    name: '漏贴.png',
    mimeType: 'image/png',
    buffer: Buffer.from(files.blank, 'base64'),
  })
  await run.click()
  const verdict = page.getByRole('status', { name: '检测判定' })
  await expect(verdict.getByText('不合格', { exact: true })).toBeVisible()
  await expect(verdict).toContainText(/外观相似度.*0%.*87%/)
  await expect(verdict).toContainText(/标签存在.*NG.*贴标位置.*未评估/)
  await expect(page.locator('.trial-json')).toHaveCount(0)
  expect(calibrated?.region.width).toBeCloseTo(0.53, 1)
  expect(previewDefinition?.workflow?.nodes.find((n) => n.kind === 'reference')?.sample).toEqual(
    calibrated,
  )
  expect(calibrationBytes).toBeTruthy()
  expect(trialBytes).toBeTruthy()
  expect(calibrationBytes).not.toEqual(trialBytes)
  await page.getByRole('dialog').screenshot({path:test.info().outputPath('贴标检查.png')})
  await page.getByRole('button', { name: '关闭弹窗' }).click()
  await expect(page.getByText('未通过 · 第 1 帧')).toBeVisible()
  await page.getByRole('button', { name: '保存草稿' }).click()
  await page.getByRole('button', { name: '纸盒正标' }).click()
  await node(page, 'reference').click()
  await expect(page.getByAltText('已保存的基准区域')).toBeVisible()
  await expect(page.getByLabel('最低相似度')).toHaveValue('87')
  await page.getByRole('button', { name: '返回列表' }).click()
  await page.getByRole('button', { name: '用于设备' }).click()
  await expect(page.getByRole('dialog').getByRole('button', { name: /待绑定设备/ })).toBeDisabled()
  await page
    .getByRole('dialog')
    .getByRole('button', { name: /贴标台/ })
    .click()
  await node(page, 'reference').click()
  await expect(page.getByAltText('已保存的基准区域')).toBeVisible()
  await page.getByLabel('应用名称').fill('线末贴标')
  await page.getByRole('button', { name: '保存草稿' }).click()
  await expect(page.getByRole('heading', { name: '贴标台' })).toBeVisible()
  await page.getByRole('button', { name: '线末贴标' }).click()
  await page
    .getByRole('combobox', { name: '摄像头', exact: true })
    .click()
  await page.getByRole('option',{name:target.cameras[1].name}).click()
  await node(page, 'reference').click()
  await expect(page.getByAltText('已保存的基准区域')).toHaveCount(0)
  await expect(page.getByRole('button', { name: '标定合格样图' })).toBeVisible()
  expect(target.applications[0].draft.definition.rules).toEqual([])
  expect(
    target.applications[0].draft.definition.workflow?.nodes.find((n) => n.kind === 'reference')
      ?.sample,
  ).toEqual(calibrated)
})


test('a blank template accepts dropped nodes and upstream steps from an input port', async ({page}) => {
  await page.route('**/api/**', route=>route.fulfill({json:{devices:[],models:[],templates:[]}}))
  await page.goto('/inspection/templates')
  await page.getByRole('button',{name:'新建模板'}).click()
  const hold=page.getByRole('button',{name:'本件内保持',exact:true})
  await expect(hold).toBeDisabled()
  await expect(hold).toContainText('仅连续检测可用')
  const board=page.getByLabel('工作流画布')
  await page.getByRole('button',{name:'返回结果',exact:true}).dragTo(board,{targetPosition:{x:260,y:290}})
  const output=node(page,'output')
  const pos=await center(output)
  const bounds=(await board.boundingBox())!
  expect(Math.abs(pos.x-bounds.x-260)).toBeLessThan(8)
  expect(Math.abs(pos.y-bounds.y-290)).toBeLessThan(8)
  await drag(page,output.locator('.target'),{x:pos.x-60,y:pos.y-140})
  await expect(page.getByRole('menuitem',{name:'本件内保持'})).toHaveCount(0)
  await page.getByRole('menuitem',{name:'任一通过'}).click()
  const upstream=node(page,'any')
  const edgeId=(await upstream.getAttribute('data-node'))+':'+(await output.getAttribute('data-node'))
  await expect(page.locator('[data-workflow-edge="'+edgeId+'"]')).toHaveCount(1)
  const before=await upstream.getAttribute('transform')
  const origin=await center(upstream)
  await drag(page,upstream,{x:origin.x+60,y:origin.y+30})
  await expect(upstream).not.toHaveAttribute('transform',before!)
  await page.getByRole('button',{name:'放大画布'}).click()
  await expect(page.getByRole('button',{name:'110%'})).toBeVisible()
  for(const width of [1440,2560,3840]){
    await page.setViewportSize({width,height:1000})
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true)
  }
  await page.getByRole('button',{name:'工作流设置',exact:true}).click()
  await page.getByRole('combobox',{name:'触发方式'}).click()
  await page.getByRole('option',{name:'连续检测',exact:true}).click()
  await expect(hold).toBeEnabled()
  await hold.click()
  await hold.click()
  const held=node(page,'hold')
  await expect(held).toHaveCount(2)
  const [first,second]=await Promise.all([held.first().boundingBox(),held.last().boundingBox()])
  expect(second!.y).toBeGreaterThanOrEqual(first!.y+first!.height)
})
