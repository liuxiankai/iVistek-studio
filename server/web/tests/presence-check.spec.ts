import { test, expect, type Page } from '@playwright/test'
import type { ApplicationInput, Plugin } from '../src/features/detection/api'
import { singlePlanApplication, saveApplication } from './fixtures/detection-apps'
import { detectionPlugin } from './fixtures/scene-plugins'

const plugin: Plugin = {
  id: 'presence_check', name: '齐套漏装检查', description: '', version: '1.0.0',
  api_version: 3, config_version: 1, result_version: 1, tasks: ['detect'],
  capabilities: { inputs: ['detections'], stateful: true, can_complete: true },
}
const categories = [
  { id: 'a', name: 'A01', description: '零件一', color: '#123456', class_index: 0 },
  { id: 'b', name: 'B01', description: '零件二', color: '#654321', class_index: 1 },
]
const original = singlePlanApplication({
  id: 'app', name: '装配检查', revision: 1, created_at: '', updated_at: '',
  config: {
    name: '装配检查', project_id: 'project', model_id: 'model', station_id: 'station', source_id: 'source',
    plugin_id: plugin.id, plugin_name: plugin.name, plugin_version: plugin.version, plugin_contract: plugin,
    plugin_config: { required: [] }, confidence: .25, image_size: 640, device: 'auto',
    capture_fps: 5, capture_width: 1280, duration_seconds: 300, project_name: '项目', model_name: '模型',
    model_sha256: '', station_name: '工位', source_name: '视频', task: 'detect', categories,
  },
})

async function select(page: Page, label: string, option: string) {
  await page.getByLabel(label, { exact: true }).locator('.n-base-suffix').click()
  await page.locator('.n-base-select-option:visible').filter({ hasText: option }).click()
  await page.getByRole('dialog').locator('.n-card-header').click()
}

test('required list is explicit, quantity survives scene switching and save/reopen, model changes invalidate it', async ({ page }) => {
  let app = structuredClone(original)
  let saved: ApplicationInput | undefined
  await page.route('**/api/**', route => {
    const path = new URL(route.request().url()).pathname
    if (['POST', 'PUT'].includes(route.request().method())) {
      saved = route.request().postDataJSON() as ApplicationInput
      app = saveApplication(app, saved)
      return route.fulfill({ json: app })
    }
    if (path === '/api/detection/apps') return route.fulfill({ json: { items: [app], total: 1 } })
    if (path.endsWith('/sessions')) return route.fulfill({ json: { items: [], total: 0 } })
    if (path.endsWith('/plugins')) return route.fulfill({ json: [plugin, detectionPlugin] })
    if (path === '/api/projects') return route.fulfill({ json: { items: [{ id: 'project', name: '项目' }], total: 1 } })
    if (path.endsWith('/models')) return route.fulfill({ json: { items: [{ id: 'model', name: '模型' }, { id: 'other', name: '其他模型' }], total: 2 } })
    if (path.endsWith('/categories')) return route.fulfill({ json: path.includes('/other/') ? [categories[1]] : categories })
    if (path === '/api/stations' || path === '/api/stations/station') {
      const station = { id: 'station', name: '工位', online: true, sources: [{ id: 'source', name: '视频', enabled: true }] }
      return route.fulfill({ json: path === '/api/stations' ? { items: [station], total: 1 } : station })
    }
    return route.fulfill({ status: 404 })
  })
  await page.goto('/detection')
  await page.getByRole('button', { name: '配置', exact: true }).click()
  await expect(page.getByRole('button', { name: '保存应用' })).toBeDisabled()
  await page.getByRole('checkbox', { name: 'A01 · 零件一', exact: true }).check()
  await page.getByRole('textbox', { name: '必装数量 A01' }).fill('2')
  await select(page, '场景插件', '通用目标检测')
  await select(page, '场景插件', '齐套漏装检查')
  await expect(page.getByRole('textbox', { name: '必装数量 A01' })).toHaveValue('2')
  await page.getByRole('button', { name: '保存应用' }).click()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  expect(saved?.plans[0]?.plugin_config).toEqual({ required: [{ category_id: 'a', quantity: 2 }] })
  await page.getByRole('button', { name: '配置', exact: true }).click()
  await expect(page.getByRole('checkbox', { name: 'A01 · 零件一', exact: true })).toBeChecked()
  await expect(page.getByRole('textbox', { name: '必装数量 A01' })).toHaveValue('2')
  await select(page, '模型版本', '其他模型')
  await expect(page.getByRole('button', { name: '保存应用' })).toBeDisabled()
  await expect(page.getByRole('alert')).toContainText('新模型不存在的类别')
  await page.getByRole('button', { name: '清空选择' }).click()
  await page.getByRole('button', { name: '全选类别' }).click()
  await expect(page.getByRole('checkbox', { name: 'B01 · 零件二', exact: true })).toBeChecked()
  await expect(page.getByRole('button', { name: '保存应用' })).toBeEnabled()
})

for (const variant of ['current', 'pass', 'fail', 'abnormal', 'malformed'] as const) {
  test(`presence result ${variant} uses explicit final status and required quantities`, async ({ page }) => {
    await page.route('**/api/**', route => route.fulfill({ json: { items: [], total: 0 } }))
    await page.goto('/')
    await page.evaluate(async ({ variant, plugin }) => {
      const vuePath = '/node_modules/.vite/deps/vue.js'
      const componentPath = '/src/features/detection/plugins/SceneResult.vue'
      const { createApp, h } = await import(/* @vite-ignore */ vuePath)
      const { default: Component } = await import(/* @vite-ignore */ componentPath)
      const final = variant === 'pass' || variant === 'fail'
      const detected = variant === 'pass' ? 2 : 1
      const result = { plugin_result_version: 1, scene: {
        outcome: variant === 'pass' ? 'pass' : final ? 'fail' : 'incomplete', terminal: final,
        message: '', counts: { a: detected }, details: { complete_observation: true,
          checks: [{ category_id: 'a', name: 'A01', required: 2, detected, missing: variant === 'malformed' ? 0 : 2 - detected }],
        },
      } }
      const element = document.createElement('div')
      document.body.replaceChildren(element)
      createApp({ render: () => h(Component, { result, historical: final || variant === 'abnormal',
        session: { id: 'session', state: final ? 'completed' : variant === 'abnormal' ? 'failed' : 'running',
          context: { plugin_id: plugin.id, plugin_contract: plugin, task: 'detect' } },
      }) }).mount(element)
    }, { variant, plugin })
    if (variant === 'malformed') {
      await expect(page.getByText('场景结果格式无效，已停止展示场景判定。')).toBeVisible()
      return
    }
    const panel = page.getByRole('region', { name: '齐套漏装检查结果' })
    if (variant === 'current') {
      await expect(panel).toContainText('待安装 1')
      await expect(panel).not.toContainText('漏装 1')
    } else if (variant === 'abnormal') {
      await expect(panel).toContainText('尚缺 1（记录值）')
      await expect(panel).toContainText('尚未形成最终结论')
    } else {
      await expect(panel).toContainText(variant === 'pass' ? '合格 · 必装零件齐全' : '漏装 1')
    }
  })
}
