import { expect, test, type Page, type APIRequestContext } from '@playwright/test'
import { randomUUID } from 'node:crypto'

async function setup(page: Page, request: APIRequestContext) {
  const project = await (await request.post('/api/projects', { data: { name: `标注验收 ${randomUUID().slice(0, 8)}` } })).json()
  const base = `/api/projects/${project.id}`
  const category = await (await request.post(`${base}/categories`, { data: { name: 'valve', description: '阀体', color: '#3468db' } })).json()
  await request.post(`${base}/categories`, { data: { name: 'seal_ring', description: '密封圈', color: '#327b5b' } })
  const batch = await (await request.post(`${base}/imports`, { data: { name: '标注验收图片' } })).json()
  await page.goto('/projects')
  for (let index = 0; index < 2; index++) {
    const bytes = await page.evaluate((index) => {
      const c = document.createElement('canvas'); c.width = 640; c.height = 480
      const ctx = c.getContext('2d')!; ctx.fillStyle = index ? '#eef1f5' : '#e1e8f1'; ctx.fillRect(0, 0, 640, 480)
      ctx.fillStyle = '#6e7f95'; ctx.fillRect(120, 90, 320, 250); ctx.fillStyle = '#b4c3d5'; ctx.beginPath(); ctx.arc(280, 210, 65, 0, Math.PI * 2); ctx.fill()
      return c.toDataURL('image/png').split(',')[1]!
    }, index)
    expect((await request.put(`${base}/imports/${batch.id}/files/${randomUUID()}?filename=part-${index}.png`, { data: Buffer.from(bytes, 'base64') })).ok()).toBe(true)
  }
  await request.post(`${base}/imports/${batch.id}/submit`)
  await expect.poll(async () => (await (await request.get(`${base}/images`)).json()).total).toBe(2)
  const images = (await (await request.get(`${base}/images`)).json()).items
  await page.goto(`/projects/${project.id}/annotate`)
  await expect(page.locator('.canvas-message')).toHaveCount(0)
  return { base, project, category, images }
}

async function draw(page: Page) {
  const bounds = (await page.locator('.annotation-canvas image').boundingBox())!
  await page.getByRole('button', { name: '画框工具', exact: true }).click()
  await page.mouse.move(bounds.x + bounds.width * 0.18, bounds.y + bounds.height * 0.18)
  await page.mouse.down()
  await page.mouse.move(bounds.x + bounds.width * 0.7, bounds.y + bounds.height * 0.72, { steps: 8 })
  await page.mouse.up()
  await expect(page.locator('.annotation-object')).toHaveCount(1)
}

test('draw, move, resize, undo, category shortcuts and negative images persist', async ({ page, request }) => {
  test.skip(!process.env.IVISTEK_LIVE, 'Requires an isolated backend')
  const { base, project, images } = await setup(page, request)
  const errors: string[] = []; page.on('pageerror', e => errors.push(e.message))
  await draw(page)
  await expect(page.locator('.save-status')).toHaveText('已保存')
  const original = (await (await request.get(`${base}/images/${images[0].id}/annotation`)).json()).objects[0]
  expect(original.x).toBeCloseTo(0.18, 2); expect(original.width).toBeCloseTo(0.52, 2)
  await page.getByRole('button', { name: '选择工具', exact: true }).click()
  const box = (await page.locator('[data-box-id] > rect').first().boundingBox())!
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2); await page.mouse.down(); await page.mouse.move(box.x + box.width / 2 + 20, box.y + box.height / 2 + 10, { steps: 5 }); await page.mouse.up()
  await page.getByRole('button', { name: '撤销标注', exact: true }).click()
  await expect(page.locator('.save-status')).toHaveText('已保存')
  const restored = (await (await request.get(`${base}/images/${images[0].id}/annotation`)).json()).objects[0]
  expect(restored.x).toBeCloseTo(original.x, 5)
  await page.getByRole('button', { name: '重做标注', exact: true }).click()
  const handle = (await page.locator('[data-handle="se"]').boundingBox())!
  await page.mouse.move(handle.x + 4, handle.y + 4); await page.mouse.down(); await page.mouse.move(handle.x + 24, handle.y + 14, { steps: 4 }); await page.mouse.up()
  await page.keyboard.press('2')
  await expect(page.locator('.annotation-object')).toContainText('密封圈')
  await expect(page.getByRole('button', { name: '完成标注', exact: true })).toHaveCount(0)
  await expect(page.locator('.save-status')).toHaveText('已保存')
  const saved = (await (await request.get(`${base}/images/${images[0].id}/annotation`)).json())
  expect(saved.state).toBe('completed'); expect(saved.objects[0].width).toBeGreaterThan(original.width)
  for (const width of [1366, 1920]) {
    await page.setViewportSize({ width, height: width === 1366 ? 768 : 1080 })
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    await page.screenshot({ path: `var/verification/annotation-${width}.png` })
  }
  await page.getByRole('button', { name: '下一张 D', exact: true }).click()
  await expect(page.locator('.annotation-object')).toHaveCount(0)
  await page.getByRole('button', { name: '标记为无目标', exact: true }).click()
  await expect(page.locator('.save-status')).toHaveText('已保存')
  await page.reload()
  await expect(page.locator('.annotation-object')).toHaveCount(1)
  await page.getByRole('button', { name: '返回图片数据' }).click()
  await page.getByRole('link', { name: '数据质量', exact: true }).click()
  await expect(page.locator('.quality-stats')).toContainText('已标注1')
  await expect(page.locator('.quality-stats')).toContainText('无目标1')
  await page.locator('.quality-stats a').filter({ hasText: '无目标' }).click()
  await expect(page.locator('.annotation-file')).toHaveCount(1)
  await expect(page.locator('.annotation-image-nav')).toContainText('无目标')
  expect(page.url()).toContain(`/projects/${project.id}/annotate`)
  expect(errors).toEqual([])
})

test('failed autosave blocks navigation, survives reload and retries from local draft', async ({ page, request }) => {
  test.skip(!process.env.IVISTEK_LIVE, 'Requires an isolated backend')
  const { base, images } = await setup(page, request)
  let fail = true
  await page.route('**/images/*/annotation', route => route.request().method() === 'PUT' && fail
    ? route.fulfill({ status: 503, json: { message: '模拟保存失败' } }) : route.continue())
  await draw(page)
  await expect(page.getByRole('alert')).toContainText('模拟保存失败')
  await page.getByRole('button', { name: '下一张 D', exact: true }).click()
  await expect(page.locator('.annotation-heading')).toContainText(images[0].filename)
  await page.getByRole('button', { name: '返回图片数据' }).click()
  await expect(page).toHaveURL(/annotate/)
  page.on('dialog', dialog => dialog.accept())
  await page.reload()
  await expect(page.getByRole('button', { name: '恢复草稿', exact: true })).toBeVisible()
  await expect(page.locator('.annotation-object')).toHaveCount(1)
  fail = false
  await page.getByRole('button', { name: '恢复草稿', exact: true }).click()
  await expect(page.locator('.save-status')).toHaveText('已保存')
  expect((await (await request.get(`${base}/images/${images[0].id}/annotation`)).json()).objects).toHaveLength(1)
  await page.getByRole('button', { name: '下一张 D', exact: true }).click()
  await expect(page.locator('.annotation-heading')).toContainText(images[1].filename)
})

test('lost response is replayed idempotently; external update is never overwritten', async ({ page, request }) => {
  test.skip(!process.env.IVISTEK_LIVE, 'Requires an isolated backend')
  const { base, images } = await setup(page, request)
  let lost = false
  await page.route('**/images/*/annotation', async route => {
    if (route.request().method() === 'PUT' && !lost) {
      lost = true; await route.fetch(); await route.abort('failed')
    } else await route.continue()
  })
  await draw(page)
  await expect(page.locator('.save-status')).toHaveText('保存失败')
  await page.getByRole('button', { name: '重试保存' }).click()
  await expect(page.locator('.save-status')).toHaveText('已保存')
  const path = `${base}/images/${images[0].id}/annotation`
  const doc = (await (await request.get(path)).json())
  expect(doc.revision).toBe(1)
  expect((await request.put(path, { data: { task: 'detect', revision: 1, mutation_id: randomUUID(), state: 'empty', objects: [] } })).ok()).toBe(true)
  await page.locator('.annotation-object').click()
  await page.keyboard.press('2')
  await page.getByRole('button', { name: '保存', exact: true }).click()
  await expect(page.locator('.save-status')).toHaveText('保存冲突')
  expect((await (await request.get(path)).json()).state).toBe('empty')
  const download = page.waitForEvent('download')
  await page.getByRole('button', { name: '导出草稿并载入已保存版本', exact: true }).click()
  expect((await download).suggestedFilename()).toContain('annotation-')
  await expect(page.locator('.annotation-object')).toHaveCount(0)
  await expect(page.locator('.annotation-image-nav')).toContainText('无目标')
})

test('edits made during a pending save are serialized before switching images', async ({ page, request }) => {
  test.skip(!process.env.IVISTEK_LIVE, 'Requires an isolated backend')
  const { base, images } = await setup(page, request)
  let release: () => void = () => {}
  const gate = new Promise<void>(resolve => { release = resolve })
  let held = false
  await page.route('**/images/*/annotation', async route => {
    if (route.request().method() === 'PUT' && !held) {
      held = true
      const response = await route.fetch()
      await gate
      await route.fulfill({ response })
    } else await route.continue()
  })
  try {
    await draw(page)
    await expect(page.locator('.save-status')).toHaveText('正在保存…')
    await page.getByRole('button', { name: '撤销标注', exact: true }).click()
    await expect(page.locator('.annotation-object')).toHaveCount(0)
    await page.getByRole('button', { name: '下一张 D', exact: true }).click()
    await expect(page.locator('.annotation-heading')).toContainText(images[0].filename)
    release()
    await expect(page.locator('.annotation-heading')).toContainText(images[1].filename)
    const saved = (await (await request.get(`${base}/images/${images[0].id}/annotation`)).json())
    expect(saved.objects).toHaveLength(0)
    expect(saved.state).toBe('unannotated')
    expect(saved.revision).toBe(2)
  } finally { release() }
})

test('workbench adds, edits and safely deletes categories without leaving the image', async ({ page, request }) => {
  test.skip(!process.env.IVISTEK_LIVE, 'Requires an isolated backend')
  const { base, images } = await setup(page, request)
  await page.getByRole('button', { name: '添加类别', exact: true }).click()
  let dialog = page.getByRole('dialog', { name: '添加类别', exact: true })
  await dialog.getByRole('textbox', { name: '类别标识', exact: true }).fill('阀体')
  await dialog.getByRole('button', { name: '保存类别', exact: true }).click()
  await expect(dialog.getByRole('alert')).toContainText('英文字母')
  await dialog.getByRole('textbox', { name: '类别标识', exact: true }).fill('A01')
  await dialog.getByRole('textbox', { name: '中文说明', exact: true }).fill('阀盖')
  await dialog.getByRole('button', { name: '保存类别', exact: true }).click()
  await expect(dialog).toHaveCount(0)
  await expect(page.getByRole('button', { name: '选择类别 A01 · 阀盖' })).toHaveAttribute('aria-pressed', 'true')
  await draw(page)
  await expect(page.locator('.save-status')).toHaveText('已保存')
  const saved = (await (await request.get(`${base}/images/${images[0].id}/annotation`)).json())
  const id = saved.objects[0].category_id
  await page.getByRole('button', { name: '管理类别', exact: true }).click()
  await page.getByRole('button', { name: '编辑类别 A01', exact: true }).click()
  dialog = page.getByRole('dialog', { name: '编辑类别', exact: true })
  await dialog.getByRole('textbox', { name: '类别标识' }).fill('cover')
  await dialog.getByRole('textbox', { name: '中文说明' }).fill('制动阀盖')
  await dialog.getByRole('button', { name: '保存类别', exact: true }).click()
  await expect(page.locator('.annotation-object')).toContainText('cover · 制动阀盖')
  expect((await (await request.get(`${base}/images/${images[0].id}/annotation`)).json()).objects[0].category_id).toBe(id)
  await page.getByRole('button', { name: '删除类别 cover', exact: true }).click()
  dialog = page.getByRole('dialog', { name: '删除类别', exact: true })
  await dialog.getByRole('button', { name: '确认删除类别', exact: true }).click()
  await expect(dialog.getByRole('alert')).toContainText('1 个标注目标')
  await dialog.getByRole('button', { name: '保留类别', exact: true }).click()
  await page.getByRole('button', { name: '删除类别 valve', exact: true }).click()
  await page.getByRole('button', { name: '确认删除类别', exact: true }).click()
  await expect(page.getByRole('button', { name: '删除类别 valve', exact: true })).toHaveCount(0)
  await expect(page.locator('.annotation-heading')).toContainText(images[0].filename)
  await page.setViewportSize({ width: 1366, height: 768 })
  await page.screenshot({ path: 'var/verification/annotation-categories.png' })
  const remaining = (await (await request.get(`${base}/categories`)).json())
  expect(remaining.map((item: { name: string }) => item.name)).toEqual(['seal_ring', 'cover'])
})
