import { expect, test } from '@playwright/test'
import { resultSummary } from '../src/features/detection/resultSummary'
import type { Judgment } from '../src/features/detection/api'

test('observation, unfinished judgment, empty results and terminal decisions remain distinct', () => {
  const observed: Judgment = { version: 1, scope: 'historical', outcome: 'observed' }
  expect(resultSummary(observed, { state: 'stopped' }).title).toBe('检测已结束')
  expect(resultSummary(observed, { state: 'failed', error: '摄像头断开' })).toMatchObject({
    title: '检测异常结束', tone: 'warning',
  })
  expect(resultSummary(observed, { state: 'failed', error: '摄像头断开' }).detail).toContain('摄像头断开')
  expect(resultSummary(observed, { historical: true }).title).toBe('历史检测结果')
  expect(resultSummary({ ...observed, scope: 'current' }, { state: 'running' }).title).toContain('检测中')
  for (const outcome of ['pass', 'fail'] as const) {
    expect(resultSummary({ ...observed, outcome }, { state: 'stopped' }).title).toContain('未完成判定')
    expect(resultSummary({ ...observed, outcome, scope: 'final' }, { state: 'completed' }).title).toContain('最终判定')
  }
  expect(resultSummary(undefined, { state: 'failed', error: '模型加载失败' })).toMatchObject({
    title: '无有效检测结果', detail: '模型加载失败',
  })
  expect(resultSummary(undefined, { state: 'running' }).title).toBe('暂无有效判定')
  expect(resultSummary({ ...observed, outcome: 'incomplete' }, { state: 'stopped' }).title).toContain('结果待确认')
  expect(resultSummary({ ...observed, scope: 'final' }, { state: 'completed' }).title).toBe('无有效检测结果')
})

test('records distinguish observation and failure, with whole-session counts independent of selected evidence', async ({ page }) => {
  const judgment = { version: 1, scope: 'historical', outcome: 'observed' }
  const observed = { id: 'observed', app_id: 'app', app_name: '检测应用', station_id: 'station', station_name: '工位',
    product_id: 'SN-OBSERVED', plan_name: '方案', state: 'stopped', end_reason: 'source_ended',
    error: '', created_at: '2026-11-13T08:00:00Z', ended_at: '2026-11-13T08:01:00Z',
    processed: 100, evidence_saved: 1, judgment }
  const plugin = { id: 'object_detection', name: '通用目标检测', version: '1.2.0', api_version: 2,
    config_version: 1, result_version: 2, tasks: ['detect'], capabilities: { inputs: ['detections'], stateful: true, can_complete: false } }
  const packet = (count: number) => ({ plugin_result_version: 2, judgment, detections: [],
    scene: { outcome: 'observed', counts: { part: count }, message: '', details: { aggregation: 'session_peak',
      observed: [{ id: 'part', name: '零件 A', count }] } } })
  await page.route('**/api/detection/**', route => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith('/records')) return route.fulfill({ json: { items: [observed, {
      ...observed, id: 'failed', product_id: 'SN-FAILED', state: 'failed', processed: 0,
      error: '模型加载失败', judgment: { version: 1, scope: 'none', outcome: 'unknown' },
    }], total: 2, page: 1, page_size: 20 } })
    if (path.endsWith('/sessions/observed')) return route.fulfill({ json: {
      ...observed, context: { name: '检测应用', plugin_id: plugin.id, plugin_name: plugin.name,
        plugin_version: plugin.version, plugin_contract: plugin, task: 'detect', categories: [
          { id: 'part', name: 'part', description: '零件 A', class_index: 0, color: '#3468db' },
        ] }, last_result: packet(2),
    } })
    if (path.endsWith('/evidence')) return route.fulfill({ json: { items: [{ id: 1, sequence: 1,
      reason: 'first', outcome: 'observed', message: '', created_at: observed.created_at, has_image: false }],
      total: 1, saved: 1, page: 1, page_size: 20 } })
    if (path.endsWith('/evidence/1')) return route.fulfill({ json: { result: packet(1) } })
    return route.fulfill({ status: 404 })
  })
  await page.goto('/detection-records')
  const row = page.getByRole('row').filter({ hasText: 'SN-OBSERVED' })
  await expect(row).toContainText('检测已结束')
  await expect(row).not.toContainText('无最终判定')
  const failed = page.getByRole('row').filter({ hasText: 'SN-FAILED' })
  await expect(failed).toContainText('无有效检测结果')
  await expect(failed).toContainText('模型加载失败')
  await row.getByRole('button', { name: '查看记录' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByRole('region', { name: '本次检测结果汇总' })).toContainText('零件 A已检测')
  await expect(dialog.locator('.evidence-content')).toContainText('零件 A已检测')
  await expect(dialog.locator('.judgment-summary').first()).toContainText('检测已结束')
})
