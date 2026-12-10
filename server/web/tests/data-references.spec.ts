import {setStyle} from './fixtures/pro-settings'
import { expect, test, type Page } from '@playwright/test'

const project = 'a'.repeat(32), versionId = 'b'.repeat(32), childId = 'c'.repeat(32), image = 'd'.repeat(32)
const stamp = '2026-12-01T01:00:00Z'
const report = { total: 2, objects: 2, empty_images: 0, excluded: 0, splits: { train: 1, val: 1, test: 0 }, warnings: [], errors: [], categories: [], changes: {} }
const version = { id: versionId, project_id: project, name: '基准版本', description: '', base_version_id: null, created_at: stamp, report, options: {} }
const child = { ...version, id: childId, name: '迭代版本', base_version_id: versionId }
const reference = { kind: 'derived_version', id: childId, name: '迭代版本', label: '后续版本', href: `/projects/${project}/datasets?version=${childId}`, state: '', via_id: '', via_name: '' }
const preview = { can_delete: true, fingerprint: 'f'.repeat(64), image_count: 2, trashed_count: 1, retained_trashed_count: 0, reclaimable_images: 1, reclaimable_bytes: 2048, reclaimable_complete: true, importing: false, archived: false, references: { items: [], total: 0, page: 1, page_size: 50 } }

async function setup(page: Page) {
  await page.route('**/api/**', route => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith('/thumbnail')) return route.fulfill({ contentType: 'image/svg+xml', body: '<svg xmlns="http://www.w3.org/2000/svg" width="80" height="60"><rect width="80" height="60" fill="#e5eaf0"/><circle cx="40" cy="30" r="18" fill="#879ab5"/></svg>' })
    if (path === `/api/projects/${project}`) return route.fulfill({ json: { id: project, name: '引用管理项目', task: 'detect', description: '', image_count: 2, category_count: 1, archived: false, created_at: stamp, updated_at: stamp } })
    if (path.endsWith('/datasets')) return route.fulfill({ json: { items: [version, child], total: 2, page: 1, page_size: 20 } })
    if (path.endsWith(`/datasets/${versionId}`)) return route.fulfill({ json: version })
    if (path.endsWith(`/datasets/${childId}`)) return route.fulfill({ json: child })
    if (path.endsWith('/imports')) return route.fulfill({ json: [] })
    return route.fulfill({ json: { items: [], total: 0, page: 1, page_size: 48 } })
  })
}

async function openImpact(page: Page) {
  await page.getByRole('button', { name: '更多版本操作' }).click()
  await page.getByRole('menuitem', { name: '查看删除影响' }).click()
}

test('version impact blocks deletion and follows exact derived version within the page', async ({ page }) => {
  await setup(page)
  let deletes = 0
  await page.route('**/datasets/*/deletion-preview', route => route.fulfill({ json: { ...preview, can_delete: false, references: { items: [reference], total: 1, page: 1, page_size: 50 } } }))
  await page.route('**/datasets/*/delete', route => { deletes++; return route.fulfill({ status: 409 }) })
  await page.goto(`/projects/${project}/datasets?version=${versionId}`)
  await openImpact(page)
  const dialog = page.getByRole('dialog', { name: '数据集引用与删除影响' })
  await expect(dialog).toContainText('有 1 项引用或占用，当前不能删除')
  await expect(dialog.getByRole('button', { name: '确认删除版本' })).toBeDisabled()
  await page.screenshot({ path: 'var/verification/dataset-deletion-impact.png', fullPage: true })
  await dialog.getByRole('link', { name: '后续版本：迭代版本' }).click()
  await expect(page).toHaveURL(new RegExp(`version=${childId}`))
  await expect(page.getByRole('heading', { name: '迭代版本' })).toBeVisible()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await page.getByRole('region', { name: '版本信息' }).getByRole('link', { name: '基准版本' }).click()
  await expect(page.getByRole('button', { name: '查看版本 基准版本' })).toHaveAttribute('aria-current', 'true')
  expect(deletes).toBe(0)
})

test('version deletion retries exact preview and directs user to separately confirm image purge', async ({ page }) => {
  await setup(page)
  let attempts = 0, first: unknown
  await page.route('**/datasets/*/deletion-preview', route => route.fulfill({ json: preview }))
  await page.route('**/datasets/*/delete', route => {
    attempts++
    const body = route.request().postDataJSON()
    if (attempts === 1) { first = body; return route.fulfill({ status: 503, json: { message: '连接中断，请重试' } }) }
    expect(body).toEqual(first)
    return route.fulfill({ json: { name: version.name, reclaimable_images: 1, reclaimable_bytes: 2048, reclaimable_complete: true, released_bytes: 0, recycle_href: `/projects/${project}/recycle-bin?reclaimable=true` } })
  })
  await page.goto(`/projects/${project}/datasets`)
  await openImpact(page)
  const dialog = page.getByRole('dialog', { name: '数据集引用与删除影响' })
  await expect(dialog).toContainText('可回收 2.00 KiB')
  await expect(dialog).toContainText('本次删除不释放原图空间')
  await dialog.getByRole('button', { name: '关闭', exact: true }).click()
  expect(attempts).toBe(0)
  await openImpact(page)
  await dialog.getByRole('button', { name: '确认删除版本' }).click()
  await expect(dialog).toContainText('连接中断，请重试')
  await dialog.getByRole('button', { name: '确认删除版本' }).click()
  await expect(page.getByText(/已删除「基准版本」快照，本次未删除原图/)).toBeVisible()
  await page.getByRole('link', { name: '查看可清理的回收站图片' }).click()
  await expect(page.getByRole('button', { name: '可清理', exact: true })).toHaveAttribute('aria-pressed', 'true')
})

test('recycle bin links precise version and displays indirect image references', async ({ page }) => {
  await setup(page)
  await page.route('**/recycle-bin?*', route => route.fulfill({ json: { items: [{ id: image, filename: '零件.png', size_bytes: 1000, deleted_at: stamp, references: [{ kind: 'dataset_version', id: versionId, name: '基准版本' }] }], total: 1, page: 1, page_size: 48 } }))
  await page.route('**/images/*/references?*', route => route.fulfill({ json: {
    items: [{ ...reference, kind: 'training', label: '训练记录', name: '首轮训练', href: `/projects/${project}/training?task=${childId}`, state: 'succeeded', via_id: versionId, via_name: '基准版本' }],
    total: 1, page: 1, page_size: 50, can_purge: false, importing: false, archived: false, image: { deleted_at: stamp },
  } }))
  await page.goto(`/projects/${project}/recycle-bin`)
  await expect(page.getByRole('link', { name: '数据集：基准版本' })).toHaveAttribute('href', `/projects/${project}/datasets?version=${versionId}`)
  await page.getByRole('button', { name: '查看完整引用' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog).toContainText('通过数据集「基准版本」间接引用')
  await expect(dialog.getByRole('link', { name: '训练记录：首轮训练' })).toHaveAttribute('href', `/projects/${project}/training?task=${childId}`)
  await page.screenshot({ path: 'var/verification/data-references.png', fullPage: true })
})

test('failed impact requests never enable deletion and stale previews require recheck', async ({ page }) => {
  await setup(page)
  let previews = 0
  await page.route('**/datasets/*/deletion-preview', route => {
    previews++
    if (previews === 1) return route.fulfill({ status: 503, json: { message: '检查不可用' } })
    return route.fulfill({ json: preview })
  })
  await page.route('**/datasets/*/delete', route => route.fulfill({ status: 409, json: { message: '引用已变化，请重新预览并确认' } }))
  await page.goto(`/projects/${project}/datasets`)
  await openImpact(page)
  const dialog = page.getByRole('dialog', { name: '数据集引用与删除影响' })
  await expect(dialog).toContainText('检查不可用')
  await expect(dialog.getByRole('button', { name: '确认删除版本' })).toBeDisabled()
  await dialog.getByRole('button', { name: '重新检查影响' }).click()
  await dialog.getByRole('button', { name: '确认删除版本' }).click()
  await expect(dialog).toContainText('引用已变化，请重新预览并确认')
  await expect(dialog.getByRole('button', { name: '确认删除版本' })).toBeDisabled()
  await dialog.getByRole('button', {name:'关闭',exact:true}).click()
  await expect(page.getByRole('heading', { name: '基准版本' })).toBeVisible()
})

test('deleting a directly linked version never restores its stale detail', async ({ page }) => {
  await setup(page)
  let deleted = false
  await page.route(/\/api\/projects\/[^/]+\/datasets\?/, route => route.fulfill({ json: { items: deleted ? [] : [version], total: deleted ? 0 : 1, page: 1, page_size: 20 } }))
  await page.route('**/datasets/*/deletion-preview', route => route.fulfill({ json: preview }))
  await page.route('**/datasets/*/delete', route => {
    deleted = true
    return route.fulfill({ json: { name: version.name, reclaimable_images: 1, recycle_href: `/projects/${project}/recycle-bin` } })
  })
  await page.goto(`/projects/${project}/datasets?version=${versionId}`)
  await openImpact(page)
  await page.getByRole('dialog').getByRole('button', { name: '确认删除版本' }).click()
  await expect(page.getByRole('heading', { name: '还没有数据集版本' })).toBeVisible()
  await expect(page.getByRole('heading', { name: '基准版本' })).toHaveCount(0)
  await expect(page).not.toHaveURL(/version=/)
})

test('dataset creation rechecks edited settings and requires fresh warning acknowledgement', async ({ page }) => {
  await setup(page)
  const ratios: number[] = []
  await page.route('**/datasets/preview', route => {
    ratios.push(route.request().postDataJSON().train_percent)
    return route.fulfill({ json: { fingerprint: String(ratios.length), report: { ...report, warnings: ['样本需要复核'] } } })
  })
  await page.goto(`/projects/${project}/datasets`)
  await page.getByRole('button', {name:'创建版本', exact:true}).click()
  const dialog = page.getByRole('dialog', {name:'创建数据集版本'})
  await dialog.getByLabel('版本名称', {exact:true}).fill('补样')
  await dialog.getByRole('button', {name:'运行检查'}).click()
  const create = dialog.getByRole('button', {name:'创建版本', exact:true})
  await expect(create).toBeDisabled()
  await dialog.getByText('我已查看检查提示，确认按此方案创建版本').click()
  await expect(create).toBeEnabled()
  await dialog.getByRole('button', {name:'返回设置'}).click()
  await dialog.getByLabel('训练集比例').fill('70')
  await expect(dialog.getByRole('button', {name:'运行检查'})).toBeDisabled()
  await dialog.getByLabel('验证集比例').fill('30')
  await dialog.getByRole('button', {name:'运行检查'}).click()
  await expect(dialog.getByLabel('版本名称', {exact:true})).toHaveValue('补样')
  await expect(create).toBeDisabled()
  expect(ratios).toEqual([80, 70])
})

test('version checks group missing classes and preserve individual findings in both themes', async ({ page }) => {
  const warnings = [
    '类别 顶杆 在训练集中没有目标。',
    '类别 缩堵 在训练集中没有目标。',
    '类别 弹垫 在验证集中没有目标，无法充分评估该类别。',
    ...['调节簧','防尘套','密封圈'].map(name => `类别 ${name} 在训练集中没有目标。`),
    '4 张图片包含宽或高小于 3 像素的框，建议先复核。',
  ]
  await setup(page)
  const current = { ...child, name: '第四面 · 现场样本补充', description: '补充不同光照条件下的装配样本。',
    report: { ...report, total: 520, objects: 2184, empty_images: 10, splits: { train: 416, val: 78, test: 26 }, warnings,
      categories: ['顶杆','缩堵','弹垫'].map((name,i) => ({ id: String(i), name, class_index: i, train: i === 2 ? 1200 : 0, val: i === 2 ? 0 : 424, test: i === 2 ? 72 : 32 })),
      changes: { retained: 480, added: 40, changed: 12, categories_added: 0, categories_changed: 0 } } }
  await page.route(/\/api\/projects\/[^/]+\/datasets\?/, route => route.fulfill({ json: { items: [current, version], total: 2, page: 1, page_size: 20 } }))
  await page.route(`**/datasets/${childId}`, route => route.fulfill({ json: current }))
  for (const mode of ['light', 'dark']) {
    await page.goto('/')
    await page.setViewportSize({ width: 1440, height: 900 })
    await page.goto(`/projects/${project}/datasets?version=${childId}`)
  await setStyle(page,mode)
    await page.getByRole('tab', { name: /数据检查/ }).click()
    const checks = page.getByRole('region', { name: '数据检查' })
    await expect(checks).toContainText('7 条提醒')
    await expect(checks.getByText('训练集缺少 5 个类别的标注目标')).toBeVisible()
    await expect(checks.getByText('顶杆', {exact:true})).toBeVisible()
    await expect(checks.getByText('密封圈', {exact:true})).toBeHidden()
    await checks.getByRole('button',{name:'另 1 个类别'}).click()
    await expect(checks.getByText('密封圈', {exact:true})).toBeVisible()
    await checks.getByRole('button',{name:'收起类别'}).click()
    await expect(checks.getByText('4 张图片包含宽或高小于 3 像素的框')).toBeVisible()
    await expect(checks.getByText(/验证集缺少 1 个类别/)).toBeVisible()
    await expect(checks.getByText('弹垫', {exact:true})).toBeVisible()
    await expect(page.locator('html')).toHaveCSS('color-scheme', mode)
    await page.screenshot({path: `var/verification/version-checks-${mode}.png`})
  }
})
