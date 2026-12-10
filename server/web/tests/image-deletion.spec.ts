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
  return state
}

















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






