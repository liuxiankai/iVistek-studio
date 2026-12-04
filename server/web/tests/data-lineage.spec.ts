import { expect, test, type Page } from '@playwright/test'

const project = 'a'.repeat(32),
  versionId = 'b'.repeat(32),
  firstId = 'c'.repeat(32),
  oldId = 'd'.repeat(32),
  imageId = 'e'.repeat(32)
const stamp = '2026-12-01T01:00:00Z'
const version = {
  id: versionId,
  project_id: project,
  name: '固定版本 V1',
  base_version_id: null,
  created_at: stamp,
  options: {},
  report: {
    total: 2,
    objects: 2,
    empty_images: 0,
    excluded: 0,
    splits: { train: 1, val: 1, test: 0 },
    warnings: [],
    errors: [],
    categories: [],
    changes: {},
  },
}
const task = (id: string) => ({
  id,
  name: id === firstId ? '最近训练' : '历史训练',
  project_id: project,
  project_name: '来源验证项目',
  dataset_id: versionId,
  dataset_name: version.name,
  state: 'succeeded',
  options: { epochs: 1, image_size: 640, batch: 1, device: 'cpu', preset: 'test' },
  epoch: 1,
  metrics: {},
  created_at: stamp,
  log_tail: '训练完成',
  error: '',
})
const resource = (id: string) => ({
  source: 'trainer',
  kind: 'dataset',
  key: id,
  bytes: id === firstId ? 1024 : 2048,
  complete: true,
  cleanable: true,
  reason: '可再生成',
  fingerprint: 'f'.repeat(64),
  tasks: [task(id)],
})
const snapshot = (id: string) => ({
  items: [
    resource(id),
    {
      ...resource(id),
      kind: 'blob',
      key: 'f'.repeat(64),
      bytes: 4096,
      tasks: [task(firstId), task(oldId)],
    },
    { ...resource(id), kind: 'outputs', bytes: 8192, cleanable: false },
  ],
  tasks: [task(id)],
  total: 1,
  page_size: 10,
  trainer_state: 'available',
})
async function setup(page: Page) {
  const errors: string[] = []
  page.on('pageerror', (error) => errors.push(error.message))
  await page.route('**/api/**', (route) => {
    const url = new URL(route.request().url()),
      path = url.pathname
    if (route.request().method() !== 'GET') throw new Error('来源浏览不能修改数据')
    if (path === `/api/projects/${project}`)
      return route.fulfill({
        json: {
          id: project,
          name: '来源验证项目',
          task: 'detect',
          archived: false,
          image_count: 2,
          category_count: 1,
          created_at: stamp,
          updated_at: stamp,
        },
      })
    if (path === `/api/projects/${project}/training`)
      return route.fulfill({ json: { items: [task(firstId)], total: 30, page: 1, page_size: 20 } })
    if (path === `/api/projects/${project}/training/${oldId}`)
      return route.fulfill({ json: task(oldId) })
    if (path === `/api/projects/${project}/training/${firstId}`)
      return route.fulfill({ json: task(firstId) })
    if (path.endsWith('/datasets'))
      return route.fulfill({ json: { items: [version], total: 1, page: 1, page_size: 20 } })
    if (path.endsWith(`/datasets/${versionId}`)) return route.fulfill({ json: version })
    if (path.endsWith(`/datasets/${versionId}/references`))
      return route.fulfill({
        json: {
          items: [
            {
              kind: 'training',
              id: oldId,
              label: '训练记录',
              name: '历史训练',
              state: 'succeeded',
              href: `/projects/${project}/training?task=${oldId}`,
            },
          ],
          total: 1,
          page: 1,
          page_size: 50,
        },
      })
    if (path === '/api/storage/training')
      return route.fulfill({ json: snapshot(url.searchParams.get('task') ?? firstId) })
    if (path === '/api/storage')
      return route.fulfill({
        json: {
          nodes: [],
          measured_at: stamp,
          projects: [],
          transfers: [],
          purges: [],
          reclaimable_bytes: 0,
          reclaimable_images: 0,
          reclaimable_complete: true,
          evidence: { event_count: 0, used_bytes: 0, retention_days: 30, max_storage_mb: 256 },
        },
      })
    return route.fulfill({ json: { items: [], total: 0, page: 1, page_size: 20 } })
  })
  return errors
}

test('dataset to old training to exact cache and back retains source identity', async ({
  page,
}) => {
  const errors = await setup(page)
  await page.goto(`/projects/${project}/datasets?version=${versionId}`)
  await expect(page.getByRole('region', { name: '版本数据来源' })).toContainText('标注已冻结')
  await page.getByRole('button', { name: '查看使用此版本的任务与后续版本' }).click()
  await page.getByRole('link', { name: '训练记录：历史训练' }).click()
  await expect(page.locator('.training-detail h3')).toHaveText('历史训练')
  const source = page.getByRole('region', { name: '训练数据来源与占用' })
  await expect(source).toContainText('2.00 KiB')
  await expect(source).toContainText('4.00 KiB')
  await expect(source).toContainText('不是此任务独占')
  await expect(source.getByRole('link', { name: version.name })).toHaveAttribute(
    'href',
    `/projects/${project}/datasets?version=${versionId}`,
  )
  await page.screenshot({ path: 'var/verification/training-lineage.png', fullPage: true })
  await source.getByRole('link', { name: '查看此任务缓存' }).click()
  await expect(page.locator('.task-card')).toHaveCount(1)
  await expect(page.locator('.task-card')).toContainText('历史训练')
  await page.reload()
  await expect(page.locator('.task-card')).toContainText('历史训练')
  await page.getByRole('button', { name: '查看全部训练任务' }).click()
  await expect(page).not.toHaveURL(/task=/)
  await expect(page.locator('.task-card')).toContainText('最近训练')
  await page.goBack()
  await expect(page.locator('.training-detail h3')).toHaveText('历史训练')
  await page
    .getByRole('region', { name: '训练数据来源与占用' })
    .getByRole('link', { name: version.name })
    .click()
  await expect(page.getByRole('heading', { name: '固定版本 V1 固定快照' })).toBeVisible()
  await page.screenshot({ path: 'var/verification/dataset-lineage.png', fullPage: true })
  expect(errors).toEqual([])
})

test('switch training task, back and reload preserve selected identity and clear failed usage', async ({
  page,
}) => {
  const errors = await setup(page)
  await page.goto(`/projects/${project}/training?task=${oldId}`)
  await expect(page.locator('.training-detail h3')).toHaveText('历史训练')
  await page.getByRole('button', { name: '查看训练', exact: true }).click()
  await expect(page.locator('.training-detail h3')).toHaveText('最近训练')
  await expect(page).toHaveURL(new RegExp(`task=${firstId}`))
  await page.goBack()
  await expect(page.locator('.training-detail h3')).toHaveText('历史训练')
  await page.reload()
  const source = page.getByRole('region', { name: '训练数据来源与占用' })
  await expect(source).toContainText('2.00 KiB')
  await page.route('**/api/storage/training?*', (route) =>
    route.fulfill({ status: 503, json: { message: '统计离线' } }),
  )
  await source.getByRole('button', { name: '刷新来源与占用' }).click()
  await expect(source).toContainText('缓存占用未知：统计离线')
  await expect(source).not.toContainText('2.00 KiB')
  await expect(source.getByRole('link', { name: version.name })).toBeVisible()
  expect(errors).toEqual([])
})

test('offline trainer does not report zero and late prior task response is discarded', async ({
  page,
}) => {
  const errors = await setup(page)
  let release: () => void = () => {}
  const held = new Promise<void>((resolve) => {
    release = resolve
  })
  let entered = false
  await page.route(`**/api/storage/training?task=${oldId}`, async (route) => {
    entered = true
    await held
    await route.fulfill({ json: snapshot(oldId) }).catch(() => {})
  })
  await page.route(`**/api/storage/training?task=${firstId}`, (route) =>
    route.fulfill({
      json: {
        ...snapshot(firstId),
        trainer_state: 'unknown',
        items: [{ ...resource(firstId), source: 'platform', kind: 'package', key: versionId }],
      },
    }),
  )
  await page.goto(`/projects/${project}/training?task=${oldId}`)
  await expect.poll(() => entered).toBe(true)
  await page.getByRole('button', { name: '查看训练', exact: true }).click()
  const source = page.getByRole('region', { name: '训练数据来源与占用' })
  await expect(source).toContainText('训练端暂不可访问')
  release()
  await expect(source.locator('.source-sizes')).toContainText('1.00 KiB（部分统计）')
  await expect(source.locator('.source-sizes').getByText('未知', { exact: true })).toHaveCount(2)
  await expect(source).not.toContainText('2.00 KiB')
  expect(errors).toEqual([])
})

test('snapshot image links to current annotation or searches recycle bin without mutation', async ({
  page,
}) => {
  const errors = await setup(page)
  let deleted = false
  await page.route(`**/datasets/${versionId}/images?*`, (route) =>
    route.fulfill({
      json: {
        items: [
          {
            id: imageId,
            filename: '原始图片.png',
            width: 100,
            height: 80,
            objects: [],
            revision: 1,
            split: 'train',
            state: 'empty',
          },
        ],
        total: 1,
        page: 1,
        page_size: 48,
      },
    }),
  )
  await page.route('**/images/*/thumbnail', (route) =>
    route.fulfill({
      contentType: 'image/svg+xml',
      body: '<svg xmlns="http://www.w3.org/2000/svg" width="100" height="80"><rect width="100" height="80" fill="#aabbd0"/></svg>',
    }),
  )
  await page.route('**/images/*/references?*', (route) =>
    route.fulfill({
      json: {
        items: [],
        total: 0,
        page: 1,
        page_size: 50,
        image: { filename: '原始图片.png', deleted_at: deleted ? stamp : null },
      },
    }),
  )
  await page.goto(`/projects/${project}/datasets?version=${versionId}`)
  await page.getByRole('button', { name: '查看版本图片 原始图片.png' }).click()
  await expect(page.getByRole('link', { name: '查看当前图片与标注' })).toHaveAttribute(
    'href',
    `/projects/${project}/annotate?image=${imageId}`,
  )
  await page.getByRole('button', { name: '关闭弹窗' }).click()
  deleted = true
  await page.getByRole('button', { name: '查看版本图片 原始图片.png' }).click()
  await expect(page.getByRole('link', { name: '查看当前图片与标注' })).toHaveCount(0)
  await page.getByRole('link', { name: '在回收站查找此图片' }).click()
  await expect(page.getByRole('textbox', { name: '搜索回收站图片' })).toHaveValue('原始图片.png')
  expect(errors).toEqual([])
})

test('failed association lookup retries and unknown task never falls back to all caches', async ({
  page,
}) => {
  await setup(page)
  let count = 0
  await page.route('**/datasets/*/references?*', (route) => {
    count++
    return route.fulfill(
      count === 1
        ? { status: 503, json: { message: '关联查询离线' } }
        : { json: { items: [], total: 0, page: 1, page_size: 50 } },
    )
  })
  await page.goto(`/projects/${project}/datasets?version=${versionId}`)
  await page.getByRole('button', { name: '查看使用此版本的任务与后续版本' }).click()
  await expect(page.getByRole('region', { name: '版本关联记录' })).toContainText('关联查询离线')
  await page.getByRole('button', { name: '重试关联查询' }).click()
  await expect(page.getByText('此版本暂无关联记录。')).toBeVisible()
  await page.route('**/api/storage/training?*', (route) =>
    route.fulfill({ status: 404, json: { message: '训练任务不存在，无法查询缓存' } }),
  )
  await page.goto(`/system/storage?section=training&task=${oldId}`)
  await expect(page.getByText('训练任务不存在，无法查询缓存')).toBeVisible()
  await expect(page.locator('.task-card')).toHaveCount(0)
  await expect(page.getByRole('button', { name: '查看全部训练任务' })).toBeEnabled()
})
