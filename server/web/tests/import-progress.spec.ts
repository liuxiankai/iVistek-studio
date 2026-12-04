import { expect, test, type Page, type Route } from '@playwright/test'
import { existsSync, readFileSync } from 'node:fs'
import type { ImportBatch } from '../src/features/projects/api'
import { batchProgress } from '../src/features/projects/importProgress'

const stamp = '2026-11-07T03:00:00Z'
const project = {
  id: 'import-demo',
  name: '现场零件检测',
  description: '',
  task: 'detect',
  archived: false,
  image_count: 221,
  category_count: 5,
  created_at: stamp,
  updated_at: stamp,
}
const batch = (overrides: Partial<ImportBatch> = {}): ImportBatch => ({
  id: 'batch-1',
  project_id: project.id,
  name: '现场视频抽帧',
  state: 'running',
  total: 20,
  succeeded: 0,
  duplicate: 0,
  failed: 0,
  pending: 20,
  created_at: stamp,
  video: {
    filename: '现场采集.mp4',
    sha256: 'a'.repeat(64),
    interval_seconds: 1,
    start_seconds: 0,
    end_seconds: 40,
    duration_seconds: 44,
    position_seconds: 20,
    extracted: 20,
    status: 'pending',
    error: '',
  },
  ...overrides,
})

async function setup(
  page: Page,
  initial: ImportBatch[] = [],
  upload?: (route: Route) => Promise<void>,
) {
  const state = { batches: initial, errors: [] as string[], submissions: 0, cancellations: 0 }
  page.on('pageerror', (error) => state.errors.push(error.message))
  await page.addInitScript(() => {
    const send = XMLHttpRequest.prototype.send
    XMLHttpRequest.prototype.send = function (body) {
      const xhr = this
      const progress = (event: Event) => {
        const detail = (event as CustomEvent<{ loaded: number; total: number }>).detail
        xhr.upload.dispatchEvent(
          new ProgressEvent('progress', { lengthComputable: true, ...detail }),
        )
      }
      window.addEventListener('test-upload-progress', progress)
      xhr.addEventListener(
        'loadend',
        () => window.removeEventListener('test-upload-progress', progress),
        { once: true },
      )
      send.call(xhr, body)
    }
  })
  await page.route('**/api/**', async (route) => {
    const path = new URL(route.request().url()).pathname
    if (path === `/api/projects/${project.id}`) return route.fulfill({ json: project })
    if (path.endsWith('/imports')) {
      if (route.request().method() === 'POST') {
        const input = route.request().postDataJSON()
        const item = batch({
          name: input.name,
          state: 'uploading',
          total: 0,
          pending: 0,
          video: input.video
            ? {
                ...batch().video!,
                ...input.video,
                sha256: '',
                duration_seconds: null,
                position_seconds: 0,
                extracted: 0,
              }
            : null,
        })
        state.batches.unshift(item)
        return route.fulfill({ json: item })
      }
      return route.fulfill({ json: state.batches })
    }
    if (route.request().method() === 'PUT') {
      if (upload) return upload(route)
      return route.fulfill({ status: 204 })
    }
    if (path.endsWith('/submit')) {
      state.submissions++
      state.batches[0].state = 'queued'
      return route.fulfill({ status: 204 })
    }
    if (path.endsWith('/cancel')) {
      state.cancellations++
      state.batches[0].state = 'cancelled'
      return route.fulfill({ status: 204 })
    }
    return route.fulfill({ status: 404 })
  })
  await page.goto(`/projects/${project.id}/imports`)
  return state
}

async function selectVideo(page: Page) {
  await page.getByRole('button', { name: '视频抽帧', exact: true }).click()
  const path = 'var/verification/import-preview.mp4'
  await page
    .getByLabel('选择导入视频')
    .setInputFiles({
      name: '现场采集.mp4',
      mimeType: 'video/mp4',
      buffer: existsSync(path) ? readFileSync(path) : Buffer.alloc(10000),
    })
}

test('video decoding, ingestion, queue and completed results have distinct progress states', async ({
  page,
}) => {
  const running = batch()
  const state = await setup(page, [
    batch({
      id: 'finished',
      name: '上一批现场图片',
      state: 'completed',
      video: null,
      total: 221,
      succeeded: 219,
      duplicate: 2,
      pending: 0,
    }),
    running,
  ])
  const card = page.locator('.batch-card').filter({ hasText: '现场视频抽帧' })
  const issuesOnly = page.getByRole('button', {name:/只看重复或失败/})
  await issuesOnly.click()
  await expect(page.locator('.batch-card')).toHaveCount(1)
  await expect(page.locator('.batch-card')).toContainText('上一批现场图片')
  await issuesOnly.click()
  await expect(page.locator('.batch-card').first()).toContainText('现场视频抽帧')
  await expect(card).toContainText('50%')
  await expect(card).toContainText('已抽取 20 张')
  await selectVideo(page)
  await page.getByLabel('结束时间（秒）', { exact: true }).fill('3')
  await page.getByLabel('批次名称', { exact: true }).click()
  await page.setViewportSize({ width: 1600, height: 1100 })
  await page.screenshot({
    path: 'var/verification/import-workspace.png',
    fullPage: true,
    animations: 'disabled',
  })
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  running.video!.status = 'completed'
  running.succeeded = 5
  await page.getByRole('button', { name: '刷新记录' }).click()
  await expect(card).toContainText('正在校验并入库')
  await expect(card).toContainText('25%')
  running.state = 'completed'
  running.succeeded = 20
  await page.getByRole('button', { name: '刷新记录' }).click()
  await expect(card).toContainText('处理完成')
  await expect(card.getByRole('progressbar')).toHaveCount(0)
  running.state = 'queued'
  await page.getByRole('button', { name: '刷新记录' }).click()
  await expect(card).toContainText('已上传，等待后台处理')
  await expect(card.locator('.import-indeterminate')).toBeVisible()
  expect(state.errors).toEqual([])
})

test('video upload shows bytes before submission, does not confuse sent bytes with accepted upload, and can stop', async ({
  page,
}) => {
  let release!: () => void
  const held = new Promise<void>((resolve) => {
    release = resolve
  })
  const state = await setup(page, [], async (route) => {
    await held
    await route.fulfill({ status: 204 }).catch(() => {})
  })
  try {
    await selectVideo(page)
    const request = page.waitForRequest('**/imports/*/video?*')
    await page.getByRole('button', { name: '上传并抽帧' }).click()
    await request
    await page.evaluate(() =>
      window.dispatchEvent(
        new CustomEvent('test-upload-progress', { detail: { loaded: 5000, total: 10000 } }),
      ),
    )
    const progress = page.locator('.video-import-box .import-progress')
    await expect(progress).toContainText('50%')
    await expect(progress).toContainText('4.9 KB')
    expect(state.submissions).toBe(0)
    await page.evaluate(() =>
      window.dispatchEvent(
        new CustomEvent('test-upload-progress', { detail: { loaded: 10000, total: 10000 } }),
      ),
    )
    await expect(progress).toContainText('文件已发送，等待服务端确认')
    expect(state.submissions).toBe(0)
    await page.getByRole('button', { name: '停止上传', exact: true }).click()
    await expect(page.getByRole('button', { name: '上传并抽帧' })).toBeEnabled()
    await expect(page.locator('.batch-card')).toContainText('已取消')
    expect(state.cancellations).toBe(1)
    expect(state.submissions).toBe(0)
    expect(state.errors).toEqual([])
  } finally {
    release()
  }
})

test('image upload reports intra-file progress and failed uploads remain recoverable', async ({
  page,
}) => {
  let release!: () => void
  const held = new Promise<void>((resolve) => {
    release = resolve
  })
  const state = await setup(page, [], async (route) => {
    await held
    await route.fulfill({ status: 503, json: { message: '存储暂时不可用' } })
  })
  await page
    .getByLabel('选择导入图片')
    .setInputFiles({ name: 'part.png', mimeType: 'image/png', buffer: Buffer.alloc(10000) })
  const request = page.waitForRequest('**/imports/*/files/*?*')
  await page.getByRole('button', { name: '开始导入' }).click()
  await request
  await page.evaluate(() =>
    window.dispatchEvent(
      new CustomEvent('test-upload-progress', { detail: { loaded: 4000, total: 10000 } }),
    ),
  )
  const progress = page.locator('.import-box .import-progress')
  await expect(progress).toContainText('40%')
  await expect(progress).toContainText('part.png')
  await expect(progress).toContainText('已处理 0 / 1 张')
  release()
  await expect(page.locator('.upload-errors')).toContainText('存储暂时不可用')
  await expect(page.locator('.batch-card')).toContainText('已取消')
  expect(state.submissions).toBe(0)
  expect(state.errors).toEqual([])
})

test('unknown duration is indeterminate and extraction never claims completion before backend confirmation', () => {
  const item = batch()
  item.video!.end_seconds = null
  item.video!.duration_seconds = null
  expect(batchProgress(item).percentage).toBeNull()
  item.video!.end_seconds = 10
  expect(batchProgress(item).percentage).toBe(99)
})

test('successful video upload hands off to persisted background progress and keeps parameter validation', async ({
  page,
}) => {
  const state = await setup(page)
  await selectVideo(page)
  await page.getByLabel('开始时间（秒）', { exact: true }).fill('2')
  await page.getByLabel('结束时间（秒）', { exact: true }).fill('1')
  await page.getByLabel('批次名称', { exact: true }).click()
  await expect(page.getByRole('button', { name: '上传并抽帧' })).toBeDisabled()
  await page.getByLabel('结束时间（秒）', { exact: true }).fill('3')
  await page.getByLabel('批次名称', { exact: true }).click()
  await page.getByRole('button', { name: '上传并抽帧' }).click()
  await expect(page.locator('.batch-card')).toContainText('已上传，等待后台处理')
  await expect(page.locator('.video-import-box .import-progress')).toHaveCount(0)
  await expect(page.getByRole('button', { name: '图片导入', exact: true })).toBeEnabled()
  expect(state.submissions).toBe(1)
  expect(state.cancellations).toBe(0)
  expect(state.errors).toEqual([])
})
