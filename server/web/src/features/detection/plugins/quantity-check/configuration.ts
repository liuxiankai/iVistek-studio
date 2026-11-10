import type { DetectionCategory } from '../../api'
import type { SceneConfig } from '../contract'

export interface QuantityConfig {
  mode: 'continuous' | 'until_decision'
  rules: { category_id: string; minimum: number; maximum: number }[]
  confirm_frames: number
  max_gap_seconds: number
  confidence: number
}
export const defaults = (): QuantityConfig => ({
  mode: 'continuous',
  rules: [{ category_id: '', minimum: 1, maximum: 1 }],
  confirm_frames: 3,
  max_gap_seconds: 2,
  confidence: 0.7,
})
const object = (value: unknown): value is Record<string, unknown> =>
  !!value && typeof value === 'object' && !Array.isArray(value)
export function readConfiguration(value: SceneConfig): QuantityConfig | null {
  if (
    Object.keys(value).some((key) => !Object.keys(defaults()).includes(key)) ||
    !['continuous', 'until_decision'].includes(String(value.mode)) ||
    !['confirm_frames', 'max_gap_seconds', 'confidence'].every(
      (key) => typeof value[key] === 'number' && Number.isFinite(value[key]),
    ) ||
    !Array.isArray(value.rules) ||
    !value.rules.every(
      (rule: unknown) =>
        object(rule) &&
        Object.keys(rule).every((key) => ['category_id', 'minimum', 'maximum'].includes(key)) &&
        typeof rule.category_id === 'string' &&
        typeof rule.minimum === 'number' &&
        Number.isFinite(rule.minimum) &&
        typeof rule.maximum === 'number' &&
        Number.isFinite(rule.maximum),
    )
  )
    return null
  return JSON.parse(JSON.stringify(value)) as QuantityConfig
}
export function configurationError(
  config: QuantityConfig,
  categories: DetectionCategory[],
): string {
  if (!config.rules.length || config.rules.length > 64) return '请配置 1～64 条数量规则。'
  const ids = config.rules.map((rule) => rule.category_id)
  if (new Set(ids).size !== ids.length) return '每个类别只能配置一条数量规则。'
  for (const rule of config.rules) {
    if (!categories.some((category) => category.id === rule.category_id))
      return '请选择模型提供的类别。'
    if (
      ![rule.minimum, rule.maximum].every((v) => Number.isInteger(v) && v >= 0 && v <= 1000) ||
      rule.minimum > rule.maximum
    )
      return '数量须为 0～1000 的整数，且下限不能大于上限。'
  }
  if (
    !Number.isInteger(config.confirm_frames) ||
    config.confirm_frames < 2 ||
    config.confirm_frames > 30
  )
    return '连续确认须为 2～30 帧。'
  if (config.max_gap_seconds < 0.2 || config.max_gap_seconds > 10)
    return '观测间隔上限须为 0.2～10 秒。'
  if (config.confidence < 0.1 || config.confidence > 1) return '计数置信度须为 0.1～1。'
  return ''
}
