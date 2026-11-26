import { computed, ref, watch, type Ref } from 'vue'
import type { PlanConfig, PlanInput, Plugin } from '../api'
import {
  readConfig,
  validateConfig,
  type EditorContext,
  type SceneConfig,
  type SceneUIRegistry,
} from './contract'

interface Draft {
  value: SceneConfig
  version: number
  error: string
}

export function useSceneEditor(
  values: Pick<PlanInput, 'plugin_id'>,
  plugins: Ref<Plugin[]>,
  context: Ref<EditorContext>,
  sceneUIRegistry: SceneUIRegistry,
  saved?: Pick<PlanConfig, 'plugin_id' | 'plugin_contract' | 'plugin_version' | 'plugin_config'>,
) {
  const drafts = new Map<string, Draft>()
  const draft = ref<Draft>()
  const componentFailed = ref(false)
  const generation = ref(0)
  const entry = computed(() => sceneUIRegistry.get(values.plugin_id))
  const manifest = computed(() => plugins.value.find((item) => item.id === values.plugin_id))
  const compatibility = computed(() =>
    sceneUIRegistry.compatibility(
      values.plugin_id,
      manifest.value,
      'config',
      manifest.value?.tasks[0] ?? 'detect',
    ),
  )

  watch(
    [() => values.plugin_id, manifest],
    () => {
      componentFailed.value = false
      generation.value++
      draft.value = undefined
      const plugin = entry.value
      const current = manifest.value
      if (!plugin || !current || compatibility.value) return
      let existing = drafts.get(values.plugin_id)
      if (!existing) {
        let value: SceneConfig | null = null
        let error = ''
        if (saved?.plugin_id === values.plugin_id) {
          const old = saved.plugin_contract
          if (
            !old ||
            old.id !== current.id ||
            old.api_version !== current.api_version ||
            old.config_version !== current.config_version
          )
            error =
              '原配置缺少版本记录或与当前插件不匹配。原规则已保留，请更新配套界面，或明确重新配置场景规则。'
          else value = readConfig(plugin, saved.plugin_config)
        } else {
          try {
            value = readConfig(plugin, plugin.defaults())
          } catch {
            /* reported below */
          }
        }
        if (!value && !error)
          error = '无法读取场景配置，原规则已保留。请修复配置，或明确重新配置场景规则。'
        existing = { value: value ?? {}, version: current.config_version, error }
        drafts.set(values.plugin_id, existing)
      }
      draft.value = existing
    },
    { immediate: true },
  )

  const configuration = computed({
    get: () => draft.value?.value ?? {},
    set: (value: SceneConfig) => {
      if (draft.value) draft.value.value = value
    },
  })
  const error = computed(
    () =>
      compatibility.value ||
      draft.value?.error ||
      (draft.value?.version !== manifest.value?.config_version
        ? '配置版本已变更，请重新打开配置。'
        : '') ||
      (componentFailed.value ? '场景界面发生异常，无法保存。请关闭配置后重试。' : ''),
  )
  const validation = computed(() =>
    !error.value && entry.value && draft.value
      ? validateConfig(entry.value, configuration.value, context.value)
      : '',
  )
  const ready = computed(() => !!draft.value && !error.value && !validation.value)

  function reset() {
    const plugin = entry.value
    const current = manifest.value
    if (!plugin || !current || compatibility.value) return
    let value: SceneConfig | null = null
    try {
      value = readConfig(plugin, plugin.defaults())
    } catch {
      /* reported below */
    }
    if (!value) return
    const next = { value, version: current.config_version, error: '' }
    drafts.set(values.plugin_id, next)
    draft.value = next
    componentFailed.value = false
    generation.value++
  }

  return {
    entry,
    manifest,
    configuration,
    error,
    validation,
    ready,
    generation,
    componentFailed,
    reset,
    canReset: computed(() => !!draft.value?.error && !compatibility.value),
  }
}
