import type { Component } from 'vue'
import type { DetectionCategory, DetectionResult, Plugin } from '../api'

export type SceneConfig = Record<string, unknown>
export interface EditorContext {
  categories: DetectionCategory[]
  stationId: string
  sourceId: string
}

/** Trusted, bundled UI extension. Backend validation remains authoritative. */
export interface SceneUI {
  id: string
  apiVersions: readonly number[]
  configVersions: readonly number[]
  resultVersions: readonly number[]
  tasks: readonly string[]
  needsCategories: boolean
  defaultForNewApplication?: boolean
  configurationTitle: string
  configurationComponent?: Component
  resultComponent?: Component
  renderWithoutResult?: boolean
  defaults(): SceneConfig
  readConfig(value: SceneConfig): SceneConfig | null
  validate(value: SceneConfig, context: EditorContext): string
  acceptsResult(scene: DetectionResult['scene']): boolean
  note: string
  waitingMessage: string
  emptyMessage: string
}

export class SceneUIRegistry {
  private readonly entries = new Map<string, SceneUI>()
  private readonly duplicates = new Set<string>()

  constructor(entries: readonly SceneUI[]) {
    for (const entry of entries) {
      if (this.entries.has(entry.id) || this.duplicates.has(entry.id)) {
        this.entries.delete(entry.id)
        this.duplicates.add(entry.id)
      } else this.entries.set(entry.id, Object.freeze(entry))
    }
  }

  get(id: string): SceneUI | undefined {
    return this.entries.get(id)
  }

  defaultPlugin(manifests: readonly Plugin[], task: string): string {
    const editable = manifests.filter((item) => !this.compatibility(item.id, item, 'config', task))
    return (
      editable.find((item) => this.get(item.id)?.defaultForNewApplication)?.id ??
      editable[0]?.id ??
      ''
    )
  }

  compatibility(
    id: string,
    manifest: Plugin | undefined,
    mode: 'config' | 'result',
    task: string,
  ): string {
    if (this.duplicates.has(id)) return '场景界面重复注册，已停用。请检查网页安装。'
    const entry = this.get(id)
    if (!entry) return '未安装此场景的界面组件，请更新网页版本。'
    if (!manifest)
      return mode === 'config'
        ? '服务端未提供此场景插件，请检查运行状态中的场景插件。'
        : '此会话缺少插件版本记录，无法解析场景结果。'
    if (manifest.id !== id || !entry.apiVersions.includes(manifest.api_version))
      return '场景接口版本不匹配，请更新配套的服务端与网页。'
    if (!entry.tasks.includes(task) || !manifest.tasks.includes(task))
      return '此场景界面不支持当前模型任务。'
    const supported = mode === 'config' ? entry.configVersions : entry.resultVersions
    const version = mode === 'config' ? manifest.config_version : manifest.result_version
    if (!supported.includes(version))
      return mode === 'config'
        ? '场景配置版本不受支持，无法编辑。请安装配套的界面组件。'
        : '场景结果版本不受支持，仅显示通用检测信息。'
    return ''
  }
}

export function readConfig(entry: SceneUI, value: SceneConfig): SceneConfig | null {
  try {
    // Editors never receive the saved application object itself.
    return entry.readConfig(JSON.parse(JSON.stringify(value)) as SceneConfig)
  } catch {
    return null
  }
}

export function validateConfig(entry: SceneUI, value: SceneConfig, context: EditorContext): string {
  try {
    return entry.validate(value, context)
  } catch {
    return '场景配置校验失败，请检查插件界面。'
  }
}
