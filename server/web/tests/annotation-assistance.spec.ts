import { expect, test, type Page, type Route } from '@playwright/test'
import type { AnnotationDocument, Box, SaveInput } from '../src/features/annotations/api'

const projectId = '1'.repeat(32), imageId = '2'.repeat(32), nextId = '3'.repeat(32)
const categoryId = '4'.repeat(32), modelId = '5'.repeat(32)
const timestamp = '2026-11-06T01:00:00Z'
const manual: Box = { id: '6'.repeat(32), category_id: categoryId, kind: 'bbox', x: 0.1, y: 0.2, width: 0.25, height: 0.4 }
const candidates = [
  { ...manual, id: '7'.repeat(32), x: 0.5, confidence: 0.92 },
  { ...manual, id: '8'.repeat(32), x: 0.8, width: 0.15, confidence: 0.76 },
]
const suggestions = { image_id: imageId, model_id: modelId, revision: 1, width: 800, height: 500, candidates, skipped: 1, limit_reached: false, untrained_category_ids: [] }
const svg = '<svg xmlns="http://www.w3.org/2000/svg" width="800" height="500"><rect width="800" height="500" fill="#e4e8ed"/><rect x="80" y="100" width="200" height="200" rx="12" fill="#9ba7b4"/><rect x="400" y="100" width="200" height="200" rx="12" fill="#9ba7b4"/><rect x="640" y="100" width="120" height="200" rx="12" fill="#9ba7b4"/></svg>'

async function setup(page: Page, options: { noModels?: boolean; archived?: boolean; empty?: boolean; modelSize?: number; expectedSize?: number; suggest?: (route: Route) => Promise<void> } = {}) {
  const state = {
    document: { task: 'detect', revision: 1, state: options.empty ? 'unannotated' : 'completed', objects: options.empty ? [] : [manual], updated_at: timestamp } as AnnotationDocument,
    writes: [] as SaveInput[],
    errors: [] as string[],
  }
  page.on('pageerror', error => state.errors.push(error.message))
  await page.route('**/api/**', async route => {
    const path = new URL(route.request().url()).pathname
    if (path === `/api/projects/${projectId}`) return route.fulfill({ json: { id: projectId, name: '零件检测', description: '', task: 'detect', archived: !!options.archived, image_count: 2, category_count: 1, created_at: timestamp, updated_at: timestamp } })
    if (path.endsWith('/categories')) return route.fulfill({ json: [{ id: categoryId, project_id: projectId, name: 'part', description: '零件', color: '#3468db', created_at: timestamp }] })
    if (path.endsWith('/quality')) return route.fulfill({ json: { total: 2, states: { completed: 1, draft: 0, empty: 0, unannotated: 1 }, categories: [], tiny_images: 0 } })
    if (path.endsWith('/original') || path.endsWith('/thumbnail')) return route.fulfill({ body: svg, contentType: 'image/svg+xml' })
    if (path.endsWith('/models')) return route.fulfill({ json: { items: options.noModels ? [] : [{ id: modelId, project_id: projectId, name: '零件模型 V1', created_at: timestamp, image_size: options.modelSize }], total: options.noModels ? 0 : 1, page: 1, page_size: 20 } })
    if (path.endsWith('/suggestions')) {
      expect(route.request().postDataJSON()).toMatchObject({ model_id: modelId, revision: 1, confidence: 0.25, image_size: options.expectedSize ?? 640, device: 'auto' })
      return options.suggest ? options.suggest(route) : route.fulfill({ json: suggestions })
    }
    if (path.endsWith('/annotation')) {
      if (path.includes(nextId)) return route.fulfill({ json: { task: 'detect', revision: 0, state: 'unannotated', objects: [], updated_at: null } })
      if (route.request().method() === 'PUT') {
        const body: SaveInput = route.request().postDataJSON()
        expect(body.revision).toBe(state.document.revision)
        state.writes.push(body)
        state.document = { ...state.document, ...body, revision: body.revision + 1 }
      }
      return route.fulfill({ json: state.document })
    }
    if (path.endsWith('/images')) return route.fulfill({ json: { items: [imageId, nextId].map((id, i) => ({ id, project_id: projectId, filename: `sample-${i + 1}.png`, width: 800, height: 500, batch_id: '9'.repeat(32), size_bytes: 100, created_at: timestamp, annotation_state: i === 0 ? state.document.state : 'unannotated' })), total: 2, page: 1, page_size: 48 } })
    return route.fulfill({ status: 404, json: { message: '未匹配请求' } })
  })
  await page.goto(`/projects/${projectId}/annotate`)
  return state
}

async function open(page: Page) {
  await page.getByRole('button', { name: '辅助标注', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '模型辅助标注' })
  await expect(dialog.getByRole('button', { name: '生成候选框', exact: true })).toBeEnabled()
  return dialog
}

test('training size is adopted explicitly, supports a non-preset size and reaches inference without changing annotations', async ({ page }) => {
  const state = await setup(page, { modelSize: 736, expectedSize: 736 })
  const dialog = await open(page)
  await expect(dialog.getByLabel('辅助标注输入尺寸', { exact: true }).locator('xpath=ancestor::*[contains(concat(" ",@class," ")," ant-select ")][1]')).toContainText('640')
  await expect(dialog).toContainText('训练输入尺寸为 736')
  await dialog.getByRole('button', { name: '使用训练尺寸' }).click()
  await expect(dialog.getByLabel('辅助标注输入尺寸', { exact: true }).locator('xpath=ancestor::*[contains(concat(" ",@class," ")," ant-select ")][1]')).toContainText('736')
  await dialog.getByRole('button', { name: '生成候选框', exact: true }).click()
  await expect(dialog.locator('[data-box-id]')).toHaveCount(3)
  expect(state.writes).toEqual([])
  expect(state.errors).toEqual([])
})







test('empty predictions remain unannotated; mismatched image results are rejected', async ({ page }) => {
  let requests = 0
  const state = await setup(page, { empty: true, suggest: route => route.fulfill({ json: ++requests === 1 ? { ...suggestions, image_id: nextId } : { ...suggestions, candidates: [], skipped: 0 } }) })
  const dialog = await open(page)
  await dialog.getByRole('button', { name: '生成候选框', exact: true }).click()
  await expect(dialog.getByRole('alert').last()).toContainText('不匹配')
  await dialog.getByRole('button', { name: '生成候选框', exact: true }).click()
  await expect(dialog).toContainText('没有可新增的候选框')
  await expect(dialog.getByRole('button', { name: '采纳选中框（0）' })).toBeDisabled()
  await dialog.getByRole('button', { name: '关闭', exact: true }).click()
  expect(state.writes).toEqual([])
  expect(state.document.state).toBe('unannotated')
  expect(state.errors).toEqual([])
})

test('first dataset explains prerequisite; archived project disables assistance', async ({ page }) => {
  await setup(page, { noModels: true })
  await page.getByRole('button', { name: '辅助标注', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '模型辅助标注' })
  await expect(dialog).toContainText('请先人工标注首批数据')
  await expect(dialog.getByRole('button', { name: '生成候选框', exact: true })).toBeDisabled()
  await page.unrouteAll({ behavior: 'wait' })
  await setup(page, { archived: true })
  await expect(page.getByRole('button', { name: '辅助标注', exact: true })).toBeDisabled()
})
