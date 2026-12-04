import { expect, test, type Page, type Route } from '@playwright/test'

const projectId = '1'.repeat(32)
const stamp = '2026-11-06T01:00:00Z'
const images = Array.from({ length: 50 }, (_, i) => ({
  id: (i + 1).toString(16).padStart(32, '0'),
  project_id: projectId,
  filename: `image-${i + 1}.png`,
  width: 640,
  height: 480,
  size_bytes: 1000,
  annotation_state: 'unannotated',
  created_at: stamp,
}))
const svg =
  '<svg xmlns="http://www.w3.org/2000/svg" width="640" height="480"><rect width="640" height="480" fill="#e5eaf0"/><rect x="130" y="80" width="360" height="300" rx="20" fill="#a9b5c4"/></svg>'

interface ClearRequest {
  request_id: string
  images: { image_id: string; revision: number }[]
}
async function setup(
  page: Page,
  options: {
    count?: number
    archived?: boolean
    clear?: (route: Route, body: ClearRequest) => Promise<void>
    bulk?: (route: Route, ids: string[]) => Promise<void>
  } = {},
) {
  const state = {
    items: images.slice(0, options.count ?? 3).map((item) => ({ ...item, annotation_revision: 3 })),
    clearRequests: [] as ClearRequest[],
    requests: [] as string[][],
    single: [] as string[],
    errors: [] as string[],
  }
  page.on('pageerror', (error) => state.errors.push(error.message))
  await page.route('**/api/**', async (route) => {
    const url = new URL(route.request().url()),
      path = url.pathname
    if (path === `/api/projects/${projectId}`)
      return route.fulfill({
        json: {
          id: projectId,
          name: '零件图片管理',
          description: '',
          task: 'detect',
          archived: !!options.archived,
          image_count: state.items.length,
          category_count: 1,
          created_at: stamp,
          updated_at: stamp,
        },
      })
    if (path.endsWith('/imports')) return route.fulfill({ json: [] })
    if (path.endsWith('/original') || path.endsWith('/thumbnail'))
      return route.fulfill({ body: svg, contentType: 'image/svg+xml' })
    if (path.endsWith('/bulk-clear-annotations')) {
      const body: ClearRequest = route.request().postDataJSON()
      state.clearRequests.push(body)
      if (options.clear) return options.clear(route, body)
      return route.fulfill({
        json: { cleared_ids: body.images.map((item) => item.image_id), skipped: [] },
      })
    }
    if (path.endsWith('/bulk-delete')) {
      const ids: string[] = route.request().postDataJSON().image_ids
      state.requests.push(ids)
      if (options.bulk) return options.bulk(route, ids)
      state.items = state.items.filter((item) => !ids.includes(item.id))
      return route.fulfill({ json: { deleted_ids: ids, already_deleted_ids: [], skipped: [] } })
    }
    if (route.request().method() === 'DELETE') {
      const id = path.split('/').at(-1)!
      state.single.push(id)
      state.items = state.items.filter((item) => item.id !== id)
      return route.fulfill({ status: 204 })
    }
    if (path.endsWith('/images')) {
      const current = Number(url.searchParams.get('page') || 1)
      const matching = state.items.filter((item) =>
        item.filename.includes(url.searchParams.get('search') || ''),
      )
      return route.fulfill({
        json: {
          items: matching.slice((current - 1) * 48, current * 48),
          total: matching.length,
          page: current,
          page_size: 48,
        },
      })
    }
    return route.fulfill({ status: 404, json: { message: '未匹配请求' } })
  })
  await page.goto(`/projects/${projectId}/images`)
  await expect(page.locator('.image-card')).toHaveCount(Math.min(state.items.length, 48))
  return state
}

async function dragCards(page: Page, from: number, to: number, modifier?: 'Control' | 'Shift') {
  const cards = page.locator('.image-card')
  const a = (await cards.nth(from).boundingBox())!,
    b = (await cards.nth(to).boundingBox())!
  if (modifier) await page.keyboard.down(modifier)
  await page.mouse.move(a.x + a.width / 2, a.y + 70)
  await page.mouse.down()
  await page.mouse.move(b.x + b.width / 2, b.y + 100, { steps: 8 })
  await page.mouse.up()
  if (modifier) await page.keyboard.up(modifier)
}

test('marquee selects exact images, toggles, adds, cancels and keeps preview and batch actions', async ({
  page,
}) => {
  const state = await setup(page, { count: 8 })
  await dragCards(page, 0, 1)
  await expect(page.locator('.image-card.is-selected')).toHaveCount(2)
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await dragCards(page, 1, 2, 'Control')
  await expect(
    page.getByRole('checkbox', { name: '选择图片 image-1.png', exact: true }),
  ).toBeChecked()
  await expect(
    page.getByRole('checkbox', { name: '选择图片 image-2.png', exact: true }),
  ).not.toBeChecked()
  await expect(
    page.getByRole('checkbox', { name: '选择图片 image-3.png', exact: true }),
  ).toBeChecked()
  await dragCards(page, 0, 1, 'Shift')
  await expect(page.locator('.image-card.is-selected')).toHaveCount(3)
  await dragCards(page, 2, 1)
  await expect(page.locator('.image-card.is-selected')).toHaveCount(2)
  const a = (await page.locator('.image-card').first().boundingBox())!
  await page.mouse.move(a.x + 50, a.y + 70)
  await page.mouse.down()
  await page.mouse.move(a.x + 100, a.y + 110)
  await expect(page.locator('.image-marquee')).toBeVisible()
  await page.keyboard.press('Escape')
  await page.mouse.up()
  await expect(page.locator('.image-card.is-selected')).toHaveCount(2)
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await page.getByRole('button', { name: '批量清空标注', exact: true }).click()
  const clear = page.getByRole('dialog', { name: '批量清空标注' })
  await expect(clear).toContainText('所选 2 张')
  await expect(clear).toContainText('image-2.png')
  await expect(clear).toContainText('image-3.png')
  await clear.getByRole('button', { name: '保留标注' }).click()
  await page.getByRole('button', { name: '查看图片 image-1.png', exact: true }).click()
  await expect(page.getByRole('dialog', { name: 'image-1.png' })).toBeVisible()
  await page.keyboard.press('Escape')
  await page
    .getByRole('button', { name: '查看图片 image-1.png', exact: true })
    .click({ modifiers: ['Control'] })
  await expect(page.locator('.image-card.is-selected')).toHaveCount(3)
  await expect(page.getByRole('dialog')).toHaveCount(0)
  expect(state.clearRequests).toEqual([])
  expect(state.errors).toEqual([])
})

test('Escape after pointer release restores the previous selection once and respects manual edits and dialogs', async ({
  page,
}) => {
  const state = await setup(page, { count: 8 })
  await dragCards(page, 0, 1)
  await page.keyboard.press('Escape')
  await expect(page.locator('.image-card.is-selected')).toHaveCount(0)
  await dragCards(page, 0, 1)
  await dragCards(page, 1, 2, 'Control')
  await page.keyboard.press('Escape')
  await expect(
    page.getByRole('checkbox', { name: '选择图片 image-1.png', exact: true }),
  ).toBeChecked()
  await expect(
    page.getByRole('checkbox', { name: '选择图片 image-2.png', exact: true }),
  ).toBeChecked()
  await expect(
    page.getByRole('checkbox', { name: '选择图片 image-3.png', exact: true }),
  ).not.toBeChecked()
  await page.keyboard.press('Escape')
  await expect(page.locator('.image-card.is-selected')).toHaveCount(2)
  await dragCards(page, 1, 2)
  await page.getByRole('textbox', { name: '搜索图片' }).focus()
  await page.keyboard.press('Escape')
  await expect(page.locator('.image-card.is-selected')).toHaveCount(2)
  await page.getByRole('button', { name: '批量删除', exact: true }).click()
  await page.keyboard.press('Escape')
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await page.keyboard.press('Escape')
  await expect(page.locator('.image-card.is-selected')).toHaveCount(2)
  await dragCards(page, 0, 1)
  await page.getByRole('checkbox', { name: '选择图片 image-3.png', exact: true }).check()
  await page.keyboard.press('Escape')
  await expect(page.locator('.image-card.is-selected')).toHaveCount(3)
  await dragCards(page, 0, 1)
  await page.getByRole('button', { name: '取消选择', exact: true }).click()
  await page.keyboard.press('Escape')
  await expect(page.locator('.image-card.is-selected')).toHaveCount(0)
  expect(state.requests).toEqual([])
  expect(state.single).toEqual([])
  expect(state.errors).toEqual([])
})

test('marquee scrolls through current page, cancels on interruption and stays disabled when archived', async ({
  page,
}) => {
  await setup(page, { count: 50 })
  const a = (await page.locator('.image-card').first().boundingBox())!
  await page.mouse.move(a.x + 50, a.y + 70)
  await page.mouse.down()
  await page.mouse.move(a.x + a.width - 10, 890, { steps: 10 })
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBeGreaterThan(150)
  await expect.poll(() => page.locator('.image-card.is-selected').count()).toBeGreaterThan(2)
  await page.mouse.up()
  const scroll = await page.evaluate(() => window.scrollY)
  await page.waitForTimeout(120)
  expect(await page.evaluate(() => window.scrollY)).toBe(scroll)
  await page.getByRole('button', { name: '下一页', exact: true }).click()
  await expect(page.locator('.image-card')).toHaveCount(2)
  await page.keyboard.press('Escape')
  await expect(page.locator('.image-card.is-selected')).toHaveCount(0)
  await page.evaluate(() => window.scrollTo(0, 0))
  const b = (await page.locator('.image-card').first().boundingBox())!
  await page.mouse.move(b.x + 50, b.y + 70)
  await page.mouse.down()
  await page.mouse.move(b.x + 120, b.y + 120)
  await page.evaluate(() => window.dispatchEvent(new Event('blur')))
  await page.mouse.up()
  await expect(page.locator('.image-card.is-selected')).toHaveCount(0)
  await expect(page.locator('.image-marquee')).toHaveCount(0)
  await page.unrouteAll()
  await setup(page, { count: 4, archived: true })
  await dragCards(page, 0, 1)
  await expect(page.locator('.image-card.is-selected')).toHaveCount(0)
  await expect(page.locator('.image-marquee')).toHaveCount(0)
})

test('single deletion is visible, preview offers deletion, and cancellation writes nothing', async ({
  page,
}) => {
  const state = await setup(page)
  const button = page.getByRole('button', { name: '删除图片 image-1.png', exact: true })
  await expect(button).toHaveCSS('opacity', '1')
  await button.click()
  let dialog = page.getByRole('dialog', { name: '删除图片', exact: true })
  await expect(dialog).toContainText('image-1.png')
  await dialog.getByRole('button', { name: '保留图片' }).click()
  expect(state.single).toEqual([])
  await page.getByRole('button', { name: '查看图片 image-1.png' }).click()
  const preview = page.getByRole('dialog', { name: 'image-1.png' })
  await expect(preview.getByRole('region', { name: '图片引用关系' })).toHaveCount(0)
  await preview.getByRole('button', { name: '下一张图片' }).click()
  const second = page.getByRole('dialog', { name: 'image-2.png' })
  await expect(second).toBeVisible()
  await second.getByRole('button', { name: '上一张图片' }).focus()
  await page.keyboard.press('ArrowLeft')
  await expect(preview).toBeVisible()
  await preview.getByRole('button', { name: '图片信息' }).click()
  await page
    .getByRole('dialog', { name: 'image-1.png' })
    .getByRole('button', { name: '删除图片', exact: true })
    .click()
  dialog = page.getByRole('dialog', { name: '删除图片', exact: true })
  await dialog.getByRole('button', { name: '确认删除', exact: true }).click()
  await expect(dialog).toHaveCount(0)
  await expect(page.locator('.image-card')).toHaveCount(2)
  expect(state.single).toEqual([images[0].id])
  expect(state.errors).toEqual([])
})

test('bulk deletion retains exact selection on retry and reports protected images', async ({
  page,
}) => {
  let attempt = 0
  let release!: () => void
  const pending = new Promise<void>((resolve) => {
    release = resolve
  })
  const state = await setup(page, {
    bulk: async (route, ids) => {
      if (++attempt === 1)
        return route.fulfill({ status: 503, json: { message: '暂时无法删除，请重试' } })
      await pending
      state.items = state.items.filter((item) => item.id !== ids[0])
      return route.fulfill({
        json: {
          deleted_ids: [ids[0]],
          already_deleted_ids: [],
          skipped: [
            { id: ids[1], filename: 'image-2.png', reason: '图片被数据版本引用，不能删除' },
            {
              id: ids[2],
              filename: 'image-3.png',
              reason: '图片已有标注，请先清空目标并重置为未标注',
            },
          ],
        },
      })
    },
  })
  await page.getByRole('checkbox', { name: '全选当前页' }).check()
  await expect(page.locator('.image-selection-bar')).toContainText('已选 3 张')
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.screenshot({ path: 'var/verification/image-bulk-selection.png', fullPage: true })
  await page.getByRole('button', { name: '批量删除', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '批量删除图片', exact: true })
  await expect(dialog).toContainText('所选的 3 张图片')
  await dialog.getByRole('button', { name: '确认删除', exact: true }).click()
  await expect(dialog.getByRole('alert')).toContainText('暂时无法删除')
  await dialog.getByRole('button', { name: '确认删除', exact: true }).click()
  await expect(dialog.getByRole('button', { name: '正在删除…' })).toBeDisabled()
  await page.keyboard.press('Escape')
  await expect(dialog).toBeVisible()
  await page
    .getByRole('link', { name: '类别与样例', exact: true })
    .evaluate((element) => (element as HTMLElement).click())
  await expect(page).toHaveURL(`/projects/${projectId}/images`)
  release()
  await expect(dialog).toContainText('未删除 2 张')
  await expect(dialog).toContainText('图片被数据版本引用')
  await expect(dialog).toContainText('图片已有标注')
  expect(state.requests[0]).toEqual(state.requests[1])
  await dialog.getByRole('button', { name: '关闭', exact: true }).click()
  await expect(page.locator('.image-card')).toHaveCount(2)
  await expect(page.locator('.image-selection-bar')).toContainText('已选 0 张')
  expect(state.errors).toEqual([])
})

test('page and filter changes clear selection; deleting last page returns to previous page', async ({
  page,
}) => {
  const state = await setup(page, { count: 50 })
  await page.getByRole('checkbox', { name: '选择图片 image-1.png', exact: true }).check()
  await page.getByRole('button', { name: '下一页', exact: true }).click()
  await expect(page.locator('.image-card')).toHaveCount(2)
  await expect(page.locator('.image-selection-bar')).toContainText('已选 0 张')
  await page.getByRole('checkbox', { name: '全选当前页' }).check()
  await page.getByRole('button', { name: '批量删除', exact: true }).click()
  await page.getByRole('dialog').getByRole('button', { name: '确认删除', exact: true }).click()
  await expect(page.locator('.pagination')).toContainText('第 1 / 1 页')
  expect(state.requests[0]).toEqual(images.slice(48).map((item) => item.id))
  await page.getByRole('checkbox', { name: '全选当前页' }).check()
  await page.getByRole('textbox', { name: '搜索图片', exact: true }).fill('image-1.png')
  await page.getByRole('button', { name: '搜索', exact: true }).click()
  await expect(page.locator('.image-card')).toHaveCount(1)
  await expect(page.locator('.image-selection-bar')).toContainText('已选 0 张')
  await expect(page.getByRole('button', { name: '批量删除', exact: true })).toHaveCount(0)
  expect(state.errors).toEqual([])
})

test('archived projects remain read-only in grid and original preview', async ({ page }) => {
  const state = await setup(page, { archived: true })
  await expect(page.getByRole('checkbox')).toHaveCount(0)
  await expect(page.getByRole('button', { name: /删除/ })).toHaveCount(0)
  await expect(page.getByRole('button', { name: '批量清空标注', exact: true })).toHaveCount(0)
  await page.getByRole('button', { name: '查看图片 image-1.png' }).click()
  await page.getByRole('dialog').getByRole('button', { name: '图片信息' }).click()
  await expect(
    page.getByRole('dialog').getByRole('button', { name: '删除图片', exact: true }),
  ).toHaveCount(0)
  expect(state.requests).toEqual([])
  expect(state.errors).toEqual([])
})

test('preview crosses a filtered page boundary and reads references only on demand', async ({
  page,
}) => {
  const state = await setup(page, { count: 50 })
  const target = state.items[48]!
  target.annotation_state = 'completed'
  const refs: string[] = []
  await page.route('**/references?*', async (route) => {
    refs.push(route.request().url())
    await route.fulfill({ json: { items: [], total: 0, page: 1, page_size: 20, image: target } })
  })
  await page.route('**/annotation', (route) =>
    route.fulfill({ json: { objects: [{ id: 'box', x: 0.2, y: 0.3, width: 0.4, height: 0.25 }] } }),
  )
  const search = page.getByRole('textbox', { name: '搜索图片', exact: true })
  await search.fill('image-')
  await page.getByRole('button', { name: '搜索', exact: true }).click()
  await expect(page.locator('.image-card')).toHaveCount(48)
  await search.fill('尚未提交的搜索')
  await page.getByRole('button', { name: '查看图片 image-48.png' }).click()
  await page.getByRole('dialog').getByRole('button', { name: '放大预览' }).click()
  await expect(page.getByRole('button', { name: '适应画面', exact: true })).toHaveText('150%')
  await page.getByRole('dialog').getByRole('button', { name: '下一张图片' }).click()
  await expect(page.getByRole('button', { name: '适应画面', exact: true })).toHaveText('100%')
  const dialog = page.getByRole('dialog', { name: target.filename })
  await expect(dialog).toContainText('49 / 50')
  await expect(dialog.locator('svg rect[vector-effect]')).toHaveCount(1)
  await dialog.getByRole('button', { name: '标注框', exact: true }).click()
  await expect(dialog.locator('rect[vector-effect]')).toHaveCount(0)
  expect(refs).toHaveLength(0)
  await dialog.getByRole('button', { name: '图片信息' }).click()
  await expect(dialog).toContainText('暂无引用记录')
  expect(refs).toHaveLength(1)
  await dialog.getByRole('button', { name: '图片信息' }).click()
  await dialog.screenshot({
    path: 'var/verification/data-design-preview.png',
    animations: 'disabled',
  })
  await page.keyboard.press('Escape')
  await expect(page.locator('.image-card')).toHaveCount(2)
  expect(state.errors).toEqual([])
})

test('bulk annotation clearing confirms exact scope, retries the same revisions and reports conflicts', async ({
  page,
}) => {
  let attempts = 0
  let release!: () => void
  const gate = new Promise<void>((resolve) => {
    release = resolve
  })
  const state = await setup(page, {
    clear: async (route, body) => {
      if (++attempts === 1)
        return route.fulfill({ status: 503, json: { message: '暂时无法清空，请重试' } })
      await gate
      return route.fulfill({
        json: {
          cleared_ids: [body.images[0].image_id],
          skipped: [{ id: body.images[1].image_id, reason: '标注已在其他页面更新，请刷新后检查' }],
        },
      })
    },
  })
  await expect(page.getByRole('button', { name: '批量清空标注', exact: true })).toHaveCount(0)
  for (const index of [1, 2])
    await page.getByRole('checkbox', { name: `选择图片 image-${index}.png`, exact: true }).check()
  await page.getByRole('button', { name: '批量清空标注', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '批量清空标注', exact: true })
  await expect(dialog).toContainText('所选 2 张图片')
  await expect(dialog).toContainText('不能撤销')
  await expect(dialog).not.toContainText('image-3.png')
  await dialog.getByRole('button', { name: '保留标注' }).click()
  expect(state.clearRequests).toEqual([])
  await page.getByRole('button', { name: '批量清空标注', exact: true }).click()
  await dialog.getByRole('button', { name: '确认清空标注' }).click()
  await expect(dialog.getByRole('alert')).toContainText('暂时无法清空')
  await dialog.getByRole('button', { name: '确认清空标注' }).click()
  await expect(dialog.getByRole('button', { name: '确认清空标注' })).toBeDisabled()
  await page.keyboard.press('Escape')
  await expect(dialog).toBeVisible()
  await page
    .getByRole('link', { name: '类别与样例', exact: true })
    .evaluate((element) => (element as HTMLElement).click())
  await expect(page).toHaveURL(`/projects/${projectId}/images`)
  release()
  await expect(dialog).toContainText('已清空 1 张，未清空 1 张')
  await expect(dialog).toContainText('image-2.png')
  expect(state.clearRequests[0]).toEqual(state.clearRequests[1])
  expect(state.clearRequests[0].images).toEqual(
    images.slice(0, 2).map((item) => ({ image_id: item.id, revision: 3 })),
  )
  await dialog.getByRole('button', { name: '关闭', exact: true }).click()
  await expect(page.locator('.image-card')).toHaveCount(3)
  await expect(page.locator('.image-selection-bar')).toContainText('已选 0 张')
  expect(state.single).toEqual([])
  expect(state.requests).toEqual([])
  expect(state.errors).toEqual([])
})

test('bulk annotation clearing succeeds and keeps all images', async ({ page }) => {
  const state = await setup(page)
  await page.getByRole('checkbox', { name: '全选当前页' }).check()
  await page.getByRole('button', { name: '批量清空标注', exact: true }).click()
  await page.getByRole('dialog').getByRole('button', { name: '确认清空标注' }).click()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(page.locator('.image-card')).toHaveCount(3)
  expect(state.clearRequests).toHaveLength(1)
  await expect(page.locator('.image-selection-bar')).toContainText('已选 0 张')
})
