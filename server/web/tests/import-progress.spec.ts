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







test('unknown duration is indeterminate and extraction never claims completion before backend confirmation', () => {
  const item = batch()
  item.video!.end_seconds = null
  item.video!.duration_seconds = null
  expect(batchProgress(item).percentage).toBeNull()
  item.video!.end_seconds = 10
  expect(batchProgress(item).percentage).toBe(99)
})




