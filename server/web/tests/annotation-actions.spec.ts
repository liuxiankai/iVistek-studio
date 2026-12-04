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
  await expect(page.locator('.annotation-heading')).toContainText('first.png')
  await expect(page.locator('.annotation-canvas image')).toBeVisible()
  await expect(page.locator('.canvas-message')).toHaveCount(0)
  return state
}

test('visible categories switch selected object, undo restores class; new colors exclude used colors', async ({
  page,
}) => {
  const state = await setup(page, { annotated: true })
  const group = page.getByRole('group', { name: '当前标注类别' })
  await expect(group.getByRole('button', { name: '选择类别 part · 零件' })).toBeVisible()
  await expect(group.getByRole('button', { name: '选择类别 seal · 密封圈' })).toBeVisible()
  await page.locator('.annotation-object').click()
  await group.getByRole('button', { name: '选择类别 seal · 密封圈' }).click()
  await expect(page.locator('.annotation-object')).toContainText('seal · 密封圈')
  await expect(group.getByRole('button', { name: '选择类别 seal · 密封圈' })).toHaveAttribute(
    'aria-pressed',
    'true',
  )
  await page.getByRole('button', { name: '撤销标注' }).click()
  await expect(page.locator('.annotation-object')).toContainText('part · 零件')
  for (const name of ['A01', 'A02']) {
    await page.getByRole('button', { name: '添加类别', exact: true }).click()
    const dialog = page.getByRole('dialog', { name: '添加类别' })
    await dialog.getByRole('textbox', { name: '类别标识', exact: true }).fill(name)
    await dialog.getByLabel('选择类别颜色').click()
    const swatches = await dialog
      .locator('.n-color-picker-swatch')
      .evaluateAll((nodes) => nodes.map((node) => (node as HTMLElement).style.backgroundColor))
    expect(swatches).not.toContain('rgb(52, 104, 219)')
    expect(swatches).not.toContain('rgb(50, 123, 91)')
    await dialog.locator('.n-color-picker-panel').getByRole('button', { name: '确认' }).click()
    await dialog.getByRole('button', { name: '保存类别', exact: true }).click()
    await expect(dialog).toHaveCount(0)
    await expect(
      group.getByRole('button', { name: `选择类别 ${name}`, exact: true }),
    ).toHaveAttribute('aria-pressed', 'true')
  }
  expect(new Set(state.categories.map((item) => item.color.toLowerCase())).size).toBe(4)
  await page.screenshot({
    path: 'var/verification/annotation-visible-categories.png',
    animations: 'disabled',
  })
  expect(state.errors).toEqual([])
})

test('delete current image selects neighbor, clears old URL and leaves a safe empty editor after last image', async ({
  page,
}) => {
  const state = await setup(page)
  for (const id of [first, second]) {
    await expect(page.getByRole('button', { name: '删除当前图片', exact: true })).toBeEnabled()
    await page.keyboard.press('Shift+Delete')
    const dialog = page.getByRole('dialog', { name: '删除当前图片' })
    await expect(dialog).toContainText(id === first ? 'first.png' : 'second.png')
    expect(state.deleted).not.toContain(id)
    await dialog.getByRole('button', { name: '确认删除图片' }).click()
    await expect(dialog).toHaveCount(0)
    if (id === first) {
      await expect(page.locator('.annotation-heading')).toContainText('second.png')
      await expect(page).not.toHaveURL(new RegExp(first))
    }
  }
  await expect(page.locator('.annotation-file')).toHaveCount(0)
  await expect(page.locator('.annotation-center')).toContainText('选择图片开始标注')
  await expect(page.getByRole('button', { name: '撤销标注' })).toBeDisabled()
  await expect(page.getByRole('button', { name: '删除当前图片', exact: true })).toBeDisabled()
  expect(state.deleted).toEqual([first, second])
  expect(state.errors).toEqual([])
})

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

test('negative-image shortcut cannot mark existing boxes empty; Shift Delete opens image confirmation without deleting a box', async ({
  page,
}) => {
  const state = await setup(page, { annotated: true })
  await page.locator('.annotation-object').click()
  await page.keyboard.press('n')
  await expect(page.getByRole('button', { name: '标记为无目标', exact: true })).toBeDisabled()
  await page.keyboard.press('Shift+Delete')
  const dialog = page.getByRole('dialog', { name: '删除当前图片' })
  await expect(dialog).toBeVisible()
  await expect(page.locator('.annotation-object')).toHaveCount(1)
  await dialog.getByRole('button', { name: '保留图片' }).click()
  expect(state.saves).toEqual([])
  expect(state.deleted).toEqual([])
  expect(state.documents.get(first)?.state).toBe('completed')
})

test('deletion errors retain current image and annotation; busy request prevents navigation and duplicate submit', async ({
  page,
}) => {
  let attempt = 0,
    release!: () => void
  const wait = new Promise<void>((resolve) => {
    release = resolve
  })
  const state = await setup(page, {
    annotated: true,
    remove: async (route) => {
      if (++attempt === 1)
        return route.fulfill({ status: 409, json: { message: '图片被数据集版本引用，不能删除' } })
      await wait
      return route.fulfill({ status: 503, json: { message: '暂时无法删除' } })
    },
  })
  await page.getByRole('button', { name: '删除当前图片', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '删除当前图片' })
  await dialog.getByRole('button', { name: '确认删除图片' }).click()
  await expect(dialog.getByRole('alert')).toContainText('被数据集版本引用')
  await expect(page.locator('.annotation-object')).toHaveCount(1)
  await dialog.getByRole('button', { name: '确认删除图片' }).click()
  await expect(dialog.getByRole('button', { name: '确认删除图片' })).toBeDisabled()
  await page.keyboard.press('Escape')
  await page.keyboard.press('d')
  await expect(dialog).toBeVisible()
  await expect(page.locator('.annotation-heading')).toContainText('first.png')
  release()
  await expect(dialog.getByRole('alert')).toContainText('暂时无法删除')
  await dialog.getByRole('button', { name: '保留图片' }).click()
  expect(state.documents.get(first)!.objects.length).toBe(1)
  expect(state.deleted).toEqual([first, first])
  expect(state.errors).toEqual([])
})

test('unsaved edits must be saved before deletion can be offered', async ({ page }) => {
  const state = await setup(page, { annotated: true, failSave: true })
  await page.locator('.annotation-object').click()
  await page.getByRole('button', { name: '选择类别 seal · 密封圈' }).click()
  await page.getByRole('button', { name: '删除当前图片', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('保存失败')
  await expect(page.getByRole('dialog', { name: '删除当前图片' })).toHaveCount(0)
  expect(state.deleted).toEqual([])
  await expect(page.locator('.annotation-object')).toContainText('seal · 密封圈')
})

test('page size changes cannot discard annotations when saving fails', async ({ page }) => {
  await setup(page, { annotated: true, failSave: true })
  await page.locator('.annotation-object').click()
  await page.getByRole('button', { name: '选择类别 seal · 密封圈' }).click()
  const sizes = page.locator('.annotation-pagination .pagination-size')
  await sizes.click()
  await page.locator('.n-base-select-option:visible').filter({ hasText: '24 条/页' }).click()
  await expect(page.locator('.save-status')).toHaveText('保存失败')
  await expect(sizes).toContainText('48 条/页')
  await expect(page.locator('.annotation-heading')).toContainText('first.png')
  await expect(page.locator('.annotation-object')).toContainText('seal · 密封圈')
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

async function drawBox(page: Page, offset = 0) {
  await page.getByRole('button', { name: '画框工具', exact: true }).click()
  const bounds = (await page.locator('.annotation-canvas image').boundingBox())!
  await page.mouse.move(
    bounds.x + bounds.width * (0.2 + offset),
    bounds.y + bounds.height * (0.2 + offset),
  )
  await page.mouse.down()
  await page.mouse.move(
    bounds.x + bounds.width * (0.5 + offset),
    bounds.y + bounds.height * (0.5 + offset),
    { steps: 4 },
  )
  await page.mouse.up()
}

test('saved boxes are automatically labelled, clearing the last box is unannotated and undo preserves explicit negatives', async ({
  page,
}) => {
  let release!: () => void
  const gate = new Promise<void>((resolve) => {
    release = resolve
  })
  const state = await setup(page, { beforeSave: () => gate })
  const badge = page.locator('.annotation-image-nav .annotation-state-badge')
  await expect(page.getByRole('button', { name: '完成标注', exact: true })).toHaveCount(0)
  await drawBox(page)
  await expect(page.locator('.save-status')).toHaveText('正在保存…')
  await expect(badge).toHaveText('未标注')
  release()
  await expect(badge).toHaveText('已标注')
  expect(state.documents.get(first)?.state).toBe('completed')
  await page.locator('.annotation-object').click()
  await page.keyboard.press('Delete')
  await expect(badge).toHaveText('未标注')
  expect(state.documents.get(first)?.state).toBe('unannotated')
  await page.keyboard.press('n')
  await expect(badge).toHaveText('无目标')
  await page.keyboard.press('Control+z')
  await expect(badge).toHaveText('未标注')
  await page.keyboard.press('Control+z')
  await expect(badge).toHaveText('已标注')
  await page.getByRole('button', { name: '下一张 D', exact: true }).click()
  await expect(badge).toHaveText('未标注')
  expect(state.errors).toEqual([])
})

test('failed first save does not claim the image is labelled', async ({ page }) => {
  const state = await setup(page, { failSave: true })
  await drawBox(page)
  await expect(page.locator('.save-status')).toHaveText('保存失败')
  await expect(page.locator('.annotation-image-nav .annotation-state-badge')).toHaveText('未标注')
  await expect(page.locator('.annotation-object')).toHaveCount(1)
  expect(state.documents.get(first)?.state).toBe('unannotated')
})

test('legacy local draft recovery keeps the original pending request identity and becomes labelled', async ({
  page,
}) => {
  const pending = {
    task: 'detect',
    revision: 0,
    mutation_id: 'e'.repeat(32),
    state: 'draft',
    objects: [
      {
        id: 'd'.repeat(32),
        category_id: categories[0].id,
        kind: 'bbox',
        x: 0.2,
        y: 0.2,
        width: 0.3,
        height: 0.3,
      },
    ],
  }
  await page.addInitScript(
    ({ key, pending }) =>
      localStorage.setItem(key, JSON.stringify({ revision: 0, draft: pending, pending })),
    { key: `ivistek:annotation:${projectId}:${first}`, pending },
  )
  const state = await setup(page)
  await page.getByRole('button', { name: '恢复草稿', exact: true }).click()
  await expect(page.locator('.save-status')).toHaveText('已保存')
  await expect(page.locator('.annotation-image-nav .annotation-state-badge')).toHaveText('已标注')
  expect(state.saves).toHaveLength(1)
  expect(state.saves[0]).toEqual(pending)
  expect(state.documents.get(first)?.state).toBe('completed')
  expect(state.errors).toEqual([])
})

test('drawing offers a nearby category picker with selection, shortcuts and safe dismissal', async ({
  page,
}) => {
  const state = await setup(page)
  await drawBox(page)
  const picker = page.getByRole('dialog', { name: '新标注类别' })
  await expect(picker).toBeVisible()
  await expect(picker.getByRole('button', { name: '新标注选择 part · 零件' })).toHaveAttribute(
    'aria-pressed',
    'true',
  )
  const bounds = (await picker.boundingBox())!
  expect(bounds.x).toBeGreaterThan(200)
  expect(bounds.x + bounds.width).toBeLessThanOrEqual(1280)
  expect(bounds.y + bounds.height).toBeLessThanOrEqual(900)
  await page.screenshot({
    path: 'var/verification/annotation-draw-category-picker.png',
    animations: 'disabled',
  })
  await picker.getByRole('button', { name: '新标注选择 seal · 密封圈' }).click()
  await expect(picker).toHaveCount(0)
  await expect(page.locator('.annotation-object')).toContainText('seal · 密封圈')
  await expect
    .poll(() => state.documents.get(first)?.objects[0]?.category_id)
    .toBe(categories[1].id)
  await drawBox(page, 0.1)
  await expect(picker).toBeVisible()
  await page.keyboard.press('1')
  await expect(picker).toHaveCount(0)
  await expect(page.locator('.annotation-object').last()).toContainText('part · 零件')
  await drawBox(page, 0.2)
  await page.keyboard.press('Escape')
  await expect(picker).toHaveCount(0)
  await expect(page.locator('.annotation-object')).toHaveCount(3)
  await page.getByRole('button', { name: '下一张 D', exact: true }).click()
  await expect(page.locator('.annotation-heading')).toContainText('second.png')
  await expect(picker).toHaveCount(0)
  expect(state.errors).toEqual([])
})

test('all four midpoint handles resize one axis, keep the opposite edge fixed and support undo', async ({
  page,
}) => {
  const state = await setup(page, { annotated: true })
  await page.locator('.annotation-object').click()
  await expect(page.locator('[data-handle]')).toHaveCount(8)
  await page.getByRole('button', { name: '放大画面' }).click()
  for (const direction of ['n', 'e', 's', 'w']) {
    const before = structuredClone(state.documents.get(first)!.objects[0])
    const handle = (await page.locator(`[data-handle="${direction}"]`).boundingBox())!
    const horizontal = direction === 'w' || direction === 'e'
    const delta = direction === 'n' || direction === 'w' ? -25 : 25
    await page.mouse.move(handle.x + handle.width / 2, handle.y + handle.height / 2)
    await page.mouse.down()
    await page.mouse.move(
      handle.x + handle.width / 2 + (horizontal ? delta : 15),
      handle.y + handle.height / 2 + (horizontal ? 15 : delta),
      { steps: 4 },
    )
    await page.mouse.up()
    await expect
      .poll(() => JSON.stringify(state.documents.get(first)!.objects[0]))
      .not.toBe(JSON.stringify(before))
    const after = state.documents.get(first)!.objects[0]
    if (horizontal) {
      expect(after.y).toBe(before.y)
      expect(after.height).toBe(before.height)
      expect(after.width).toBeGreaterThan(before.width)
      if (direction === 'w') expect(after.x + after.width).toBeCloseTo(before.x + before.width, 8)
      else expect(after.x).toBe(before.x)
    } else {
      expect(after.x).toBe(before.x)
      expect(after.width).toBe(before.width)
      expect(after.height).toBeGreaterThan(before.height)
      if (direction === 'n') expect(after.y + after.height).toBeCloseTo(before.y + before.height, 8)
      else expect(after.y).toBe(before.y)
    }
    await expect(page.getByRole('dialog', { name: '新标注类别' })).toHaveCount(0)
    await page.getByRole('button', { name: '撤销标注' }).click()
    await expect.poll(() => state.documents.get(first)!.objects[0]).toEqual(before)
  }
  expect(state.errors).toEqual([])
})

test('tiny accidental draws do not open the category picker', async ({ page }) => {
  await setup(page)
  await page.getByRole('button', { name: '画框工具', exact: true }).click()
  await page.locator('.annotation-canvas image').click()
  await expect(page.locator('.annotation-object')).toHaveCount(0)
  await expect(page.getByRole('dialog', { name: '新标注类别' })).toHaveCount(0)
})

test('large category picker stays inside the viewport, supports search and arrow selection', async ({
  page,
}) => {
  await page.setViewportSize({ width: 1280, height: 720 })
  const extra = Array.from({ length: 12 }, (_, index) => ({
    ...categories[0],
    id: String(index + 3).padStart(32, '0'),
    name: `extra_${index}`,
    description: '',
    color: '#b86925',
  }))
  await setup(page, { categories: [...categories, ...extra] })
  await drawBox(page, 0.45)
  const picker = page.getByRole('dialog', { name: '新标注类别' })
  await expect(picker).toBeVisible()
  const bounds = (await picker.boundingBox())!
  expect(bounds.y).toBeGreaterThanOrEqual(8)
  expect(bounds.y + bounds.height).toBeLessThanOrEqual(720)
  expect(bounds.x + bounds.width).toBeLessThanOrEqual(1280)
  await picker.getByRole('textbox', { name: '搜索新标注类别' }).fill('extra_11')
  await expect(picker.locator('.draw-category-options button')).toHaveCount(1)
  await picker.getByRole('button', { name: '新标注选择 extra_11', exact: true }).click()
  await expect(page.locator('.annotation-object')).toContainText('extra_11')
  await drawBox(page, 0.1)
  await expect(picker).toBeVisible()
  await page.keyboard.press('ArrowDown')
  await page.keyboard.press('Enter')
  await expect(picker).toHaveCount(0)
  await expect(page.locator('.annotation-object').last()).toContainText('part · 零件')
})

test('inherit copies the saved previous image into independent scaled boxes and supports undo and redo', async ({
  page,
}) => {
  const state = await setup(page, { annotated: true, secondSize: { width: 1600, height: 1000 } })
  state.documents.set(second, {
    task: 'detect',
    revision: 0,
    state: 'unannotated',
    objects: [],
    updated_at: null,
  })
  const action = page.getByRole('button', { name: '沿用上一张标注', exact: true })
  await expect(action).toBeDisabled()
  await page.locator('.annotation-object').click()
  await page.getByRole('button', { name: '选择类别 seal · 密封圈' }).click()
  // Navigation must flush this latest edit, not copy the document loaded initially.
  await page.keyboard.press('d')
  await expect(page.locator('.annotation-heading')).toContainText('second.png')
  await expect(action).toHaveAttribute('title', /first.png/)
  const source = structuredClone(state.documents.get(first)!)
  expect(source.objects[0].category_id).toBe(categories[1].id)
  const search = page.getByRole('textbox', { name: '搜索待标注图片' })
  await search.focus()
  await page.keyboard.press('r')
  await expect(page.locator('.annotation-object')).toHaveCount(0)
  await search.fill('')
  await page.locator('.annotation-heading').click()
  await page.keyboard.press('r')
  await expect(page.locator('.annotation-object')).toContainText('seal · 密封圈')
  await expect(page.locator('.annotation-object')).toContainText('640 × 400')
  await expect.poll(() => state.documents.get(second)!.objects.length).toBe(1)
  const copied = structuredClone(state.documents.get(second)!.objects[0])
  expect(copied.id).not.toBe(source.objects[0].id)
  expect(copied).toEqual({ ...source.objects[0], id: copied.id })
  await page.keyboard.press('Control+z')
  await expect(page.locator('.annotation-object')).toHaveCount(0)
  await expect.poll(() => state.documents.get(second)!.state).toBe('unannotated')
  await page.keyboard.press('Control+Shift+z')
  await expect.poll(() => state.documents.get(second)!.objects).toEqual([copied])
  expect(state.documents.get(first)).toEqual(source)
  await page.screenshot({ path: 'var/verification/annotation-inherit.png', animations: 'disabled' })
  await page.keyboard.press('Control+z')
  await page.getByRole('button', { name: '删除当前图片', exact: true }).click()
  await page
    .getByRole('dialog', { name: '删除当前图片' })
    .getByRole('button', { name: '确认删除图片' })
    .click()
  await expect(page.locator('.annotation-heading')).toContainText('first.png')
  await expect(action).toBeDisabled()
  expect(state.errors).toEqual([])
})

test('inherit asks before replacing existing boxes or negative status and cancellation leaves them intact', async ({
  page,
}) => {
  const state = await setup(page, { annotated: true })
  state.documents.get(second)!.objects[0].category_id = categories[1].id
  await page.keyboard.press('d')
  await expect(page.locator('.annotation-heading')).toContainText('second.png')
  await page.getByRole('button', { name: '沿用上一张标注', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '沿用上一张标注' })
  await expect(dialog).toContainText('first.png')
  await page.keyboard.press('a')
  await expect(page.locator('.annotation-heading')).toContainText('second.png')
  await dialog.getByRole('button', { name: '保留当前标注' }).click()
  expect(state.saves).toHaveLength(0)
  await expect(page.locator('.annotation-object')).toContainText('seal · 密封圈')
  await page.keyboard.press('r')
  await dialog.getByRole('button', { name: '替换并沿用' }).click()
  await expect(page.locator('.annotation-object')).toHaveCount(1)
  await expect(page.locator('.annotation-object')).toContainText('part · 零件')
  await page.keyboard.press('Control+z')
  await expect(page.locator('.annotation-object')).toContainText('seal · 密封圈')
  await page.locator('.annotation-object').click()
  await page.keyboard.press('Delete')
  await page.keyboard.press('n')
  await expect(page.locator('.annotation-image-nav')).toContainText('无目标')
  await page.keyboard.press('r')
  await expect(dialog).toBeVisible()
  await dialog.getByRole('button', { name: '替换并沿用' }).click()
  await expect(page.locator('.annotation-object')).toHaveCount(1)
  await page.keyboard.press('Control+z')
  await expect(page.locator('.annotation-object')).toHaveCount(0)
  await expect.poll(() => state.documents.get(second)!.state).toBe('empty')
  expect(state.errors).toEqual([])
})

test('inherit cannot use unsaved edits after navigation fails or run in an archived project', async ({
  page,
}) => {
  const options = { annotated: true, failSave: true }
  const state = await setup(page, options)
  await page.locator('.annotation-object').click()
  await page.getByRole('button', { name: '选择类别 seal · 密封圈' }).click()
  await page.keyboard.press('d')
  await expect(page.locator('.save-status')).toHaveText('保存失败')
  await expect(page.locator('.annotation-heading')).toContainText('first.png')
  await expect(page.getByRole('button', { name: '沿用上一张标注', exact: true })).toBeDisabled()
  expect(state.documents.get(first)!.objects[0].category_id).toBe(categories[0].id)
  options.failSave = false
  await page.keyboard.press('d')
  await expect(page.locator('.annotation-heading')).toContainText('second.png')
  await expect(page.getByRole('button', { name: '沿用上一张标注', exact: true })).toBeEnabled()
  await page.unrouteAll({ behavior: 'wait' })
  await setup(page, { annotated: true, archived: true })
  await page.keyboard.press('d')
  await expect(page.locator('.annotation-heading')).toContainText('second.png')
  await expect(page.getByRole('button', { name: '沿用上一张标注', exact: true })).toBeDisabled()
  await page.keyboard.press('r')
  await expect(page.getByRole('dialog', { name: '沿用上一张标注' })).toHaveCount(0)
})

test('inherit does not propagate an empty previous image', async ({ page }) => {
  const state = await setup(page)
  await page.keyboard.press('n')
  await expect(page.locator('.annotation-image-nav')).toContainText('无目标')
  await page.keyboard.press('d')
  await expect(page.locator('.annotation-heading')).toContainText('second.png')
  await expect(page.getByRole('button', { name: '沿用上一张标注', exact: true })).toBeDisabled()
  await page.keyboard.press('r')
  expect(state.documents.get(second)!.state).toBe('unannotated')
})

async function expectCurrentImageInView(page: Page) {
  await expect
    .poll(() =>
      page.locator('.annotation-file-list').evaluate((list) => {
        const active = list.querySelector('[aria-current="true"]')
        if (!active) return false
        const viewport = list.getBoundingClientRect()
        const item = active.getBoundingClientRect()
        return item.top >= viewport.top - 1 && item.bottom <= viewport.bottom + 1
      }),
    )
    .toBe(true)
}

test('image navigation scrolls the sidebar without moving the canvas or stealing focus', async ({
  page,
}) => {
  const state = await setup(page)
  const more = Array.from({ length: 30 }, (_, index) =>
    (index + 100).toString(16).padStart(32, '0'),
  )
  state.items = [first, ...more]
  for (const id of more) state.documents.set(id, structuredClone(state.documents.get(first)!))
  await page.reload()
  await expect(page.locator('.annotation-image-nav')).toContainText('1 / 31')
  const canvas = await page.locator('.annotation-canvas').boundingBox()
  // Load an offscreen item without Playwright scrolling it into view for us.
  await page
    .locator('.annotation-file')
    .nth(20)
    .evaluate((button: HTMLButtonElement) => button.click())
  await expect(page.locator('.annotation-image-nav')).toContainText('21 / 31')
  await expectCurrentImageInView(page)
  await page.getByRole('button', { name: '下一张 D', exact: true }).click()
  await expect(page.locator('.annotation-image-nav')).toContainText('22 / 31')
  await expectCurrentImageInView(page)
  // Navigation briefly disables its button; the list must not claim focus instead.
  expect(
    await page
      .locator('.annotation-file-list')
      .evaluate((list) => list.contains(document.activeElement)),
  ).toBe(false)
  await page.keyboard.press('d')
  await expect(page.locator('.annotation-image-nav')).toContainText('23 / 31')
  await expectCurrentImageInView(page)
  await page.locator('.annotation-file-list').evaluate((list) => {
    list.scrollTop = 0
  })
  await page.keyboard.press('a')
  await expect(page.locator('.annotation-image-nav')).toContainText('22 / 31')
  await expectCurrentImageInView(page)
  expect(await page.locator('.annotation-canvas').boundingBox()).toEqual(canvas)
  expect(state.errors).toEqual([])
})

test('backward navigation across a page retains the image actually left as the inheritance source', async ({
  page,
}) => {
  const state = await setup(page, { annotated: true })
  const middle = Array.from({ length: 47 }, (_, index) =>
    (index + 100).toString(16).padStart(32, '0'),
  )
  state.items = [first, ...middle, second]
  for (const id of middle) state.documents.set(id, structuredClone(state.documents.get(first)!))
  state.documents.get(second)!.objects[0].category_id = categories[1].id
  await page.reload()
  await page.getByRole('button', { name: '下一页', exact: true }).click()
  await expect(page.locator('.annotation-image-nav')).toContainText('49 / 49')
  await page.keyboard.press('a')
  await expect(page.locator('.annotation-image-nav')).toContainText('48 / 49')
  await expectCurrentImageInView(page)
  await expect(page.getByRole('button', { name: '沿用上一张标注', exact: true })).toHaveAttribute(
    'title',
    /second.png/,
  )
  await page.keyboard.press('r')
  await page
    .getByRole('dialog', { name: '沿用上一张标注' })
    .getByRole('button', { name: '替换并沿用' })
    .click()
  await expect
    .poll(() => state.documents.get(middle.at(-1)!)!.objects[0].category_id)
    .toBe(categories[1].id)
  expect(state.errors).toEqual([])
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

test('clear current annotations saves empty document and undo restores objects', async ({
  page,
}) => {
  const state = await setup(page, { annotated: true })
  await page.getByRole('button', { name: '清空当前图片标注', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '清空当前图片标注' })
  await dialog.getByRole('button', { name: '确认清空', exact: true }).click()
  await expect(dialog).toHaveCount(0)
  await expect(page.locator('.annotation-object')).toHaveCount(0)
  expect(state.saves.at(-1)?.state).toBe('unannotated')
  expect(state.saves.at(-1)?.objects).toEqual([])
  await page.getByRole('button', { name: '撤销标注' }).click()
  await expect(page.locator('.annotation-object')).toHaveCount(1)
  expect(state.errors).toEqual([])
})

test('clear save failure remains visible and does not claim success', async ({ page }) => {
  await setup(page, { annotated: true, failSave: true })
  await page.getByRole('button', { name: '清空当前图片标注', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '清空当前图片标注' })
  await dialog.getByRole('button', { name: '确认清空', exact: true }).click()
  await expect(dialog).toContainText('保存失败')
  await expect(dialog).toBeVisible()
})
