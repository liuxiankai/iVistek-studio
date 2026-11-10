import { expect, test } from '@playwright/test'
import { effectScope, nextTick, reactive, ref } from 'vue'
import { SceneUIRegistry, readConfig, validateConfig, type SceneUI } from '../src/features/detection/plugins/contract'
import { useSceneEditor } from '../src/features/detection/plugins/useSceneEditor'
import type { PlanConfig, PlanInput, Plugin } from '../src/features/detection/api'

// An independent scene demonstrates framework behavior without either bundled plugin.
const manifest: Plugin = {
  id: 'sample_counter', name: '计数检查', description: '', version: '3.0.0',
  api_version: 2, config_version: 7, result_version: 4, tasks: ['detect'],
  capabilities: { inputs: ['detections'], stateful: false, can_complete: false },
}
const extension: SceneUI = {
  id: manifest.id, apiVersions: [2], configVersions: [7], resultVersions: [4], tasks: ['detect'],
  needsCategories: false, configurationTitle: '计数规则',
  defaults: () => ({ limit: 3 }),
  readConfig: value => typeof value.limit === 'number' ? value : null,
  validate: value => typeof value.limit === 'number' && value.limit > 0 ? '' : '数量必须为正数',
  acceptsResult: () => true, note: '', waitingMessage: '', emptyMessage: '',
}
const input = (): PlanInput => ({
  name: '检查', id: 'test', inspection_item: 'default', match: {}, model_id: 'model',
  plugin_id: manifest.id, plugin_config: {}, confidence: .25, image_size: 640, device: 'auto',
})
const context = () => ref({ categories: [], stationId: 'station', sourceId: 'source' })

test('registry rejects duplicate IDs and distinguishes configuration and historical result versions', () => {
  const registry = new SceneUIRegistry([extension])
  expect(registry.compatibility(manifest.id, manifest, 'config', 'detect')).toBe('')
  expect(registry.compatibility(manifest.id, { ...manifest, config_version: 8 }, 'config', 'detect')).toContain('配置版本')
  expect(registry.compatibility(manifest.id, { ...manifest, config_version: 8 }, 'result', 'detect')).toBe('')
  expect(registry.compatibility(manifest.id, { ...manifest, result_version: 5 }, 'result', 'detect')).toContain('结果版本')
  expect(registry.compatibility(manifest.id, { ...manifest, api_version: 3 }, 'config', 'detect')).toContain('接口版本')
  expect(registry.compatibility(manifest.id, manifest, 'config', 'segment')).toContain('模型任务')
  expect(registry.compatibility(manifest.id, undefined, 'config', 'detect')).toContain('服务端未提供')
  expect(registry.compatibility(manifest.id, undefined, 'result', 'detect')).toContain('缺少插件版本')
  expect(registry.compatibility('missing', manifest, 'config', 'detect')).toContain('未安装')
  const preferred = new SceneUIRegistry([extension, { ...extension, id: 'sample_other', defaultForNewApplication: true }])
  expect(preferred.defaultPlugin([manifest, { ...manifest, id: 'sample_other' }], 'detect')).toBe('sample_other')
  expect(preferred.defaultPlugin([{ ...manifest, id: 'sample_other', config_version: 99 }, manifest], 'detect')).toBe(manifest.id)
  const duplicate = new SceneUIRegistry([extension, { ...extension }, { ...extension }])
  expect(duplicate.get(manifest.id)).toBeUndefined()
  expect(duplicate.compatibility(manifest.id, manifest, 'config', 'detect')).toContain('重复注册')
})

test('plugin readers cannot mutate saved configuration and ordinary failures fail closed', () => {
  const original = { limit: 9 }
  const mutating = { ...extension, readConfig: (value: Record<string, unknown>) => { value.limit = 4; return value } }
  expect(readConfig(mutating, original)).toEqual({ limit: 4 })
  expect(original.limit).toBe(9)
  const broken = { ...extension, readConfig: () => { throw new Error('private') }, validate: () => { throw new Error('private') } }
  expect(readConfig(broken, original)).toBeNull()
  expect(validateConfig(broken, original, context().value)).toBe('场景配置校验失败，请检查插件界面。')
})

test('scene drafts survive switching, stay isolated, and block after manifest schema changes', async () => {
  const scope = effectScope()
  try {
    const registry = new SceneUIRegistry([extension, { ...extension, id: 'sample_other' }])
    const values = reactive(input())
    const plugins = ref([manifest, { ...manifest, id: 'sample_other' }])
    const editor = scope.run(() => useSceneEditor(values, plugins, context(), registry))!
    expect(editor.ready.value).toBe(true)
    editor.configuration.value.limit = 12
    values.plugin_id = 'sample_other'
    await nextTick()
    expect(editor.configuration.value.limit).toBe(3)
    editor.configuration.value = { limit: 8 }
    values.plugin_id = manifest.id
    await nextTick()
    expect(editor.configuration.value.limit).toBe(12)
    values.plugin_id = 'sample_other'
    await nextTick()
    expect(editor.configuration.value.limit).toBe(8)
    plugins.value = [{ ...manifest, id: 'sample_other', config_version: 99 }]
    await nextTick()
    expect(editor.ready.value).toBe(false)
    expect(editor.error.value).toContain('配置版本')
    plugins.value = []
    await nextTick()
    expect(editor.ready.value).toBe(false)
  } finally { scope.stop() }
})

test('unreadable saved rules require explicit reset and never overwrite the original', () => {
  const scope = effectScope()
  try {
    const values = reactive(input())
    const saved: PlanConfig = {
      ...input(), plugin_config: { unknown: true }, plugin_contract: manifest,
      plugin_name: manifest.name, plugin_version: manifest.version, model_name: '',
      model_sha256: '', task: 'detect', categories: [],
    }
    const editor = scope.run(() => useSceneEditor(values, ref([manifest]), context(), new SceneUIRegistry([extension]), saved))!
    expect(editor.ready.value).toBe(false)
    expect(editor.error.value).toContain('无法读取')
    expect(editor.canReset.value).toBe(true)
    editor.reset()
    expect(editor.ready.value).toBe(true)
    expect(editor.configuration.value).toEqual({ limit: 3 })
    expect(saved.plugin_config).toEqual({ unknown: true })
    editor.componentFailed.value = true
    expect(editor.ready.value).toBe(false)
  } finally { scope.stop() }
})
