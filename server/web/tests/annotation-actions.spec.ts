import { expect, test, type Page, type Route } from '@playwright/test'
import type { AnnotationDocument, SaveInput } from '../src/features/annotations/api'
import type { Category } from '../src/features/projects/api'
import { categoryPalette, unusedCategoryColor } from '../src/features/projects/categoryColors'

const projectId = 'a'.repeat(32),
  first = 'b'.repeat(32),
  second = 'c'.repeat(32)
const stamp = '2026-11-07T01:00:00Z'
const categories: Category[] = [
  {
    id: '1'.repeat(32),
    project_id: projectId,
    name: 'part',
    description: '零件',
    color: '#3468DB',
    created_at: stamp,
  },
  {
    id: '2'.repeat(32),
    project_id: projectId,
    name: 'seal',
    description: '密封圈',
    color: '#327b5b',
    created_at: stamp,
  },
]
const svg =
  '<svg xmlns="http://www.w3.org/2000/svg" width="800" height="500"><rect width="800" height="500" fill="#dce3ed"/><rect x="200" y="100" width="400" height="300" fill="#a1aebc"/></svg>'

async function setup(
  page: Page,
  options: {
    annotated?: boolean
    one?: boolean
    failSave?: boolean
    beforeSave?: () => Promise<void>
    categories?: Category[]
    archived?: boolean
    secondSize?: { width: number; height: number }
    remove?: (route: Route, id: string) => Promise<void>
  } = {},
) {
  const state = {
    items: options.one ? [first] : [first, second],
    categories: structuredClone(options.categories ?? categories),
    documents: new Map<string, AnnotationDocument>(),
    saves: [] as SaveInput[],
    deleted: [] as string[],
    errors: [] as string[],
  }
  for (const id of state.items)
    state.documents.set(id, {
      task: 'detect',
      revision: 0,
      state: options.annotated ? 'completed' : 'unannotated',
      updated_at: null,
      objects: options.annotated
        ? [
            {
              id: 'd'.repeat(32),
              category_id: categories[0].id,
              kind: 'bbox',
              x: 0.2,
              y: 0.2,
              width: 0.4,
              height: 0.4,
            },
          ]
        : [],
    })
  const image = (id: string) => ({
    id,
    project_id: projectId,
    filename: id === first ? 'first.png' : 'second.png',
    width: 800,
    height: 500,
    ...(id === second ? options.secondSize : {}),
    annotation_state: state.documents.get(id)?.state,
    size_bytes: 100,
    created_at: stamp,
  })
  page.on('pageerror', (error) => state.errors.push(error.message))
  await page.route('**/api/**', async (route) => {
    const path = new URL(route.request().url()).pathname
    if (path === `/api/projects/${projectId}`)
      return route.fulfill({
        json: {
          id: projectId,
          name: '类别与标注操作',
          task: 'detect',
          archived: options.archived ?? false,
          description: '',
          image_count: state.items.length,
          category_count: state.categories.length,
          created_at: stamp,
          updated_at: stamp,
        },
      })
    if (path.endsWith('/imports')) return route.fulfill({ json: [] })
    if (path.endsWith('/categories')) {
      if (route.request().method() === 'POST') {
        const category = {
          ...route.request().postDataJSON(),
          id: String(state.categories.length + 1).repeat(32),
          project_id: projectId,
          created_at: stamp,
        }
        state.categories.push(category)
        return route.fulfill({ json: category })
      }
      return route.fulfill({ json: state.categories })
    }
    if (path.endsWith('/quality'))
      return route.fulfill({
        json: {
          total: state.items.length,
          states: { completed: 0, draft: 0, empty: 0, unannotated: state.items.length },
          categories: [],
          tiny_images: 0,
        },
      })
    if (path.endsWith('/original') || path.endsWith('/thumbnail'))
      return route.fulfill({ body: svg, contentType: 'image/svg+xml' })
    if (path.endsWith('/images')) {
      const currentPage = Number(new URL(route.request().url()).searchParams.get('page') || 1)
      return route.fulfill({
        json: {
          items: state.items.slice((currentPage - 1) * 48, currentPage * 48).map(image),
          total: state.items.length,
          page: currentPage,
          page_size: 48,
        },
      })
    }
    if (path.endsWith('/annotation')) {
      const id = path.split('/').at(-2)!
      const doc = state.documents.get(id)!
      if (route.request().method() === 'PUT') {
        await options.beforeSave?.()
        if (options.failSave)
          return route.fulfill({ status: 503, json: { message: '保存失败，请重试' } })
        const input: SaveInput = route.request().postDataJSON()
        state.saves.push(input)
        Object.assign(doc, input, {
          revision: doc.revision + 1,
          state: input.objects.length
            ? 'completed'
            : input.state === 'empty'
              ? 'empty'
              : 'unannotated',
        })
      }
      return route.fulfill({ json: doc })
    }
    const id = path.split('/').at(-1)!
    if (route.request().method() === 'DELETE') {
      state.deleted.push(id)
      if (options.remove) return options.remove(route, id)
      state.items = state.items.filter((item) => item !== id)
      return route.fulfill({ status: 204 })
    }
    if (state.items.includes(id)) return route.fulfill({ json: image(id) })
    return route.fulfill({ status: 404, json: { message: '图片已删除' } })
  })
  await page.goto(`/projects/${projectId}/annotate?image=${first}`)
  return state
}





test('negative-image shortcut saves and can be undone; typing and dialogs do not trigger shortcuts', async ({
  page,
}) => {
  const state = await setup(page)
  const mark = page.getByRole('button', { name: '标记为无目标', exact: true })
  await expect(mark).toHaveAttribute('aria-keyshortcuts', 'N')
  await expect(mark).toBeEnabled()
  await mark.focus()
  await page.keyboard.press('n')
  await expect.poll(() => state.documents.get(first)?.state).toBe('empty')
  await page.keyboard.press('Control+z')
  await expect.poll(() => state.documents.get(first)?.state).toBe('unannotated')
  const saved = state.saves.length
  await page.getByRole('button', { name: '添加类别', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '添加类别' })
  const input = dialog.getByRole('textbox', { name: '类别标识', exact: true })
  await input.press('n')
  await input.press('Shift+Delete')
  await expect(input).toHaveValue('n')
  await dialog.getByRole('button', { name: '取消', exact: true }).focus()
  await page.keyboard.press('n')
  await page.keyboard.press('Shift+Delete')
  await expect(page.getByRole('dialog', { name: '删除当前图片' })).toHaveCount(0)
  await dialog.getByRole('button', { name: '取消', exact: true }).click()
  await mark.focus()
  await mark.dispatchEvent('keydown', { key: 'n', repeat: true, bubbles: true })
  await mark.dispatchEvent('keydown', { key: 'n', isComposing: true, bubbles: true })
  expect(state.saves).toHaveLength(saved)
  expect(state.deleted).toEqual([])
})









test('category search keeps shortcut numbers stable and reveals a newly added category', async ({
  page,
}) => {
  const extra = Array.from({ length: 7 }, (_, index) => ({
    ...categories[0],
    id: `extra-${index}`,
    name: `extra_${index}`,
    description: '',
    color: categoryPalette[index + 2],
  }))
  await setup(page, { categories: [...categories, ...extra] })
  const search = page.getByRole('textbox', { name: '搜索标注类别' })
  const group = page.getByRole('group', { name: '当前标注类别' })
  await search.fill('密封')
  const seal = group.getByRole('button', { name: '选择类别 seal · 密封圈' })
  await expect(seal.locator('kbd')).toHaveText('2')
  await expect(group.getByRole('button')).toHaveCount(1)
  await page.getByRole('button', { name: '添加类别', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '添加类别' })
  await dialog.getByRole('textbox', { name: '类别标识', exact: true }).fill('new_part')
  await dialog.getByRole('button', { name: '保存类别' }).click()
  await expect(dialog).toHaveCount(0)
  await expect(search).toHaveValue('')
  await expect(
    group.getByRole('button', { name: '选择类别 new_part', exact: true }),
  ).toHaveAttribute('aria-pressed', 'true')
})





























test('color suggestions remain unique beyond preset palette', () => {
  const used = new Set(categoryPalette)
  for (let index = 0; index < 50; index++) {
    const color = unusedCategoryColor(used)
    expect(color).toMatch(/^#[0-9a-f]{6}$/)
    expect(used.has(color)).toBe(false)
    used.add(color)
  }
})



test('clear save failure remains visible and does not claim success', async ({ page }) => {
  await setup(page, { annotated: true, failSave: true })
  await page.getByRole('button', { name: '清空当前图片标注', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '清空当前图片标注' })
  await dialog.getByRole('button', { name: '确认清空', exact: true }).click()
  await expect(dialog).toContainText('保存失败')
  await expect(dialog).toBeVisible()
})
