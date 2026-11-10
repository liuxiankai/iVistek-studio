import { singlePlanApplication, sessionContext } from './fixtures/detection-apps'
import { expect, test, type Page } from '@playwright/test'
import type { Application, Plugin, Session } from '../src/features/detection/api'
import { detectionPlugin } from './fixtures/scene-plugins'

function application(plugin = detectionPlugin): Application {
  return singlePlanApplication({
    id: 'app', project_id: 'project', name: '通用现场检查', revision: 1, created_at: '', updated_at: '',
    config: { name: '通用现场检查', project_id: 'project', model_id: 'model', station_id: 'station', source_id: 'source',
      plugin_id: plugin.id, plugin_name: plugin.name, plugin_version: plugin.version, plugin_contract: plugin, plugin_config: {},
      confidence: .25, image_size: 640, device: 'auto', capture_fps: 3, capture_width: 1280, duration_seconds: 300,
      project_name: '项目', model_name: '模型', model_sha256: '', station_name: '工位', source_name: '视频', task: 'detect', categories: [],
    },
  })
}
async function mount(page: Page, app: Application, plugins: Plugin[], running = false, resultVersion = 1) {
  const state = { writes: 0, stopped: false }
  const run: Session = {
    id: 'session', app_id: app.id, app_revision: 1, station_id: 'station', source_id: 'source', station_revision: 1,
    state: running ? 'running' : 'completed', error: '', processed: 1, expires_at: 0, created_at: '', updated_at: '', context: sessionContext(app),
    last_result: { plugin_result_version: resultVersion, scene: { outcome: 'pass', terminal: true, counts: {}, message: '历史摘要' } },
  }
  await page.route('**/api/**', route => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith('/stop')) { state.stopped = true; run.state = 'stopped'; return route.fulfill({ json: run }) }
    if (['POST', 'PUT'].includes(route.request().method())) { state.writes++; return route.fulfill({ json: app }) }
    if (path === '/api/detection/apps') return route.fulfill({ json: { items: [app], total: 1 } })
    if (path.endsWith('/sessions')) return route.fulfill({ json: { items: [run], total: 1 } })
    if (path.endsWith('/latest')) return route.fulfill({ json: null })
    if (path.endsWith('/plugins')) return route.fulfill({ json: plugins })
    if (path === '/api/projects') return route.fulfill({ json: { items: [{ id: 'project', name: '项目' }], total: 1 } })
    if (path.endsWith('/models')) return route.fulfill({ json: { items: [{ id: 'model', name: '模型' }], total: 1 } })
    if (path === '/api/stations' || path === '/api/stations/station') {
      const station = { id: 'station', name: '工位', online: true, sources: [{ id: 'source', name: '视频', enabled: true }] }
      return route.fulfill({ json: path === '/api/stations' ? { items: [station], total: 1 } : station })
    }
    return route.fulfill({ status: 404 })
  })
  await page.goto('/detection')
  return state
}

test('unknown frontend scene keeps session stop control and blocks editing without losing saved rules', async ({ page }) => {
  const plugin = { ...detectionPlugin, id: 'sample_uninstalled', name: '独立检查' }
  const state = await mount(page, application(plugin), [plugin], true)
  await expect(page.getByText('未安装此场景的界面组件，请更新网页版本。')).toBeVisible()
  await page.getByRole('button', { name: '停止检测', exact: true }).click()
  expect(state.stopped).toBe(true)
  await page.getByRole('button', { name: '配置', exact: true }).click()
  await expect(page.getByRole('button', { name: '保存应用' })).toBeDisabled()
  expect(state.writes).toBe(0)
})

test('malformed saved configuration cannot silently become defaults; explicit reset only changes the draft', async ({ page }) => {
  const app = application()
  app.config.plans[0]!.plugin_config = { unknown: 'keep me' }
  const state = await mount(page, app, [detectionPlugin])
  await page.getByRole('button', { name: '配置', exact: true }).click()
  await expect(page.getByText(/无法读取场景配置，原规则已保留/)).toBeVisible()
  await expect(page.getByRole('button', { name: '保存应用' })).toBeDisabled()
  await page.getByRole('button', { name: '重新配置场景规则' }).click()
  await expect(page.getByRole('button', { name: '保存应用' })).toBeEnabled()
  await page.getByRole('button', { name: '取消', exact: true }).click()
  await page.getByRole('button', { name: '配置', exact: true }).click()
  await expect(page.getByText(/无法读取场景配置，原规则已保留/)).toBeVisible()
  expect(state.writes).toBe(0)
})

test('unavailable backend plugin and mismatched config version block saving', async ({ page }) => {
  await mount(page, application(), [{ ...detectionPlugin, config_version: 99 }])
  await page.getByRole('button', { name: '配置', exact: true }).click()
  await expect(page.getByText(/场景配置版本不受支持/)).toBeVisible()
  await expect(page.getByRole('button', { name: '保存应用' })).toBeDisabled()
  await page.getByRole('button', { name: '取消', exact: true }).click()
  await page.route('**/api/detection/plugins', route => route.fulfill({ json: [] }))
  await page.getByRole('button', { name: '配置', exact: true }).click()
  await expect(page.getByText(/服务端未提供此场景插件/)).toBeVisible()
  await expect(page.getByRole('button', { name: '保存应用' })).toBeDisabled()
})

test('historical scene rendering uses frozen contract and rejects mismatched packet version', async ({ page }) => {
  await mount(page, application(), [], false, 99)
  await expect(page.getByText('结果版本与会话记录不匹配，已停止展示场景判定。')).toBeVisible()
  await expect(page.locator('.session-history')).toContainText('历史摘要')
})

test('plugin component failure stays inside its boundary', async ({ page }) => {
  await page.route('**/api/**', route => route.fulfill({ json: { items: [], total: 0 } }))
  await page.goto('/')
  const errors: string[] = []
  page.on('pageerror', error => errors.push(error.message))
  await page.evaluate(async () => {
    const vuePath = '/node_modules/.vite/deps/vue.js'
    const boundaryPath = '/src/features/detection/plugins/PluginBoundary.vue'
    const { createApp, defineComponent, h } = await import(/* @vite-ignore */ vuePath)
    const { default: Boundary } = await import(/* @vite-ignore */ boundaryPath)
    const Broken = defineComponent({ setup() { throw new Error('plugin render failure') } })
    const element = document.createElement('div')
    document.body.appendChild(element)
    createApp({ render: () => h('div', [h('button', { onClick: () => element.dataset.stopped = 'yes' }, '测试停止'),
      h(Boundary, null, { default: () => h(Broken) })]) }).mount(element)
  })
  await expect(page.getByText(/场景界面发生异常，已停止展示/)).toBeVisible()
  await page.getByRole('button', { name: '测试停止' }).click()
  await expect(page.locator('[data-stopped="yes"]')).toHaveCount(1)
  expect(errors).toEqual([])
})
