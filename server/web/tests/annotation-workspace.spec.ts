import { expect, test, type Page } from '@playwright/test'
import { readFile } from 'node:fs/promises'
import type { AnnotationDocument } from '../src/features/annotations/api'

const projectId = '1'.repeat(32), categoryId = '2'.repeat(32)
const stamp = '2026-11-06T01:00:00Z'
const filename = '2305762_1_20260827_142925'
const frames = Array.from({ length: 24 }, (_, i) => ({ id: (i + 10).toString(16).padStart(32, '0'), project_id: projectId, batch_id: '3'.repeat(32), filename: `${filename}_${(i * 0.5).toFixed(3)}s_${String(i + 1).padStart(5, '0')}.jpg`, source_video: `${filename}.mp4`, timestamp_seconds: i * 0.5, width: 2560, height: 1440, size_bytes: 1000, created_at: stamp, annotation_state: 'unannotated' }))
const svg = '<svg xmlns="http://www.w3.org/2000/svg" width="2560" height="1440"><rect width="2560" height="1440" fill="#d6dce3"/><rect x="600" y="200" width="1280" height="1040" rx="70" fill="#99a4b1"/><circle cx="1240" cy="720" r="300" fill="#c5ced8"/><circle cx="1240" cy="720" r="220" fill="#6d7988"/><circle cx="1240" cy="720" r="90" fill="#adb9c8"/></svg>'

async function setup(page: Page) {
  const doc: AnnotationDocument = { task: 'detect', revision: 0, state: 'unannotated', objects: [], updated_at: null }
  const state = { document: doc, errors: [] as string[] }
  page.on('pageerror', error => state.errors.push(error.message))
  const image = process.env.IVISTEK_ANNOTATION_PREVIEW ? await readFile(process.env.IVISTEK_ANNOTATION_PREVIEW) : svg
  await page.route('**/api/**', async route => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith('/imports')) return route.fulfill({ json: [] })
    if (path === `/api/projects/${projectId}`) return route.fulfill({ json: { id: projectId, name: 'F8L01', description: '', task: 'detect', archived: false, image_count: 174, category_count: 0, created_at: stamp, updated_at: stamp } })
    if (path.endsWith('/categories')) {
      if (route.request().method() === 'POST') return route.fulfill({ json: { ...route.request().postDataJSON(), id: categoryId, project_id: projectId, created_at: stamp } })
      return route.fulfill({ json: [] })
    }
    if (path.endsWith('/quality')) return route.fulfill({ json: { total: 174, states: { completed: 0, empty: 0, draft: 0, unannotated: 174 }, categories: [], tiny_images: 0 } })
    if (path.endsWith('/original') || path.endsWith('/thumbnail')) return route.fulfill({ body: image, contentType: typeof image === 'string' ? 'image/svg+xml' : 'image/jpeg' })
    if (path.endsWith('/images')) return route.fulfill({ json: { items: frames, total: 174, page: 1, page_size: 48 } })
    if (path.endsWith('/annotation')) {
      if (path.includes(frames[0].id)) {
        if (route.request().method() === 'PUT') {
          const body = route.request().postDataJSON()
          expect(body.revision).toBe(state.document.revision)
          state.document = { ...state.document, ...body, revision: body.revision + 1 }
        }
        return route.fulfill({ json: state.document })
      }
      return route.fulfill({ json: doc })
    }
    return route.fulfill({ json: { items: [], total: 0 } })
  })
  await page.goto(`/projects/${projectId}/annotate`)
  await expect(page.locator('.canvas-message')).toHaveCount(0)
  return state
}

test('desktop workbench keeps video time readable and supports category setup, drawing, undo and navigation', async ({ page }) => {
  await page.setViewportSize({ width: 1920, height: 1080 })
  const state = await setup(page)
  await expect(page.locator('.annotation-file').first()).toContainText('00:00.000')
  await expect(page.locator('.annotation-file').nth(1)).toContainText('00:00.500')
  await expect(page.locator('.annotation-inspector')).toContainText('先添加一个类别')
  await expect(page.getByRole('button', { name: '画框工具', exact: true })).toBeDisabled()
  await page.screenshot({ path: 'var/verification/annotation-workspace-empty.png', animations: 'disabled' })
  await page.getByRole('button', { name: '添加类别', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '添加类别', exact: true })
  await dialog.getByRole('textbox', { name: '类别标识', exact: true }).fill('part')
  await dialog.getByRole('textbox', { name: '中文说明', exact: true }).fill('检测零件')
  await dialog.getByRole('button', { name: '保存类别', exact: true }).click()
  await expect(dialog).toHaveCount(0)
  const bounds = (await page.locator('.annotation-canvas image').boundingBox())!
  await page.getByRole('button', { name: '画框工具', exact: true }).click()
  await page.mouse.move(bounds.x + bounds.width * 0.39, bounds.y + bounds.height * 0.4)
  await page.mouse.down()
  await page.mouse.move(bounds.x + bounds.width * 0.63, bounds.y + bounds.height * 0.68, { steps: 5 })
  await page.mouse.up()
  await expect(page.locator('.annotation-object')).toHaveCount(1)
  await expect.poll(() => state.document.objects.length).toBe(1)
  await page.getByRole('button', { name: '撤销标注', exact: true }).click()
  await expect(page.locator('.annotation-object')).toHaveCount(0)
  await page.getByRole('button', { name: '重做标注', exact: true }).click()
  await expect(page.locator('.annotation-object')).toHaveCount(1)
  for (const [width, height] of [[1920, 1080], [1366, 768]]) {
    await page.setViewportSize({ width, height })
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth && document.documentElement.scrollHeight <= innerHeight)).toBe(true)
    const canvas = (await page.locator('.annotation-canvas').boundingBox())!
    expect(canvas.width).toBeGreaterThan(650)
    const tools = page.locator('.canvas-tools')
    expect(await tools.evaluate(node => node.scrollWidth <= node.clientWidth)).toBe(true)
    await page.screenshot({ path: `var/verification/annotation-workspace-${width}.png`, animations: 'disabled' })
  }
  await page.getByRole('button', { name: '下一张 D', exact: true }).click()
  await expect(page.locator('.annotation-heading')).toContainText('0.500s')
  await expect(page.locator('.annotation-object')).toHaveCount(0)
  await page.locator('nav[aria-label="主导航"] .n-menu-item').first().click()
  await expect(page).toHaveURL('/projects')
  await expect(page.locator('.layout')).not.toHaveClass(/is-annotating/)
  expect(state.errors).toEqual([])
})
