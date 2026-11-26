import type { DetectionCategory } from '../../api'
import type { SceneConfig } from '../contract'

export interface PresenceConfig {
  required: { category_id: string; quantity: number }[]
}

export function readConfiguration(value: SceneConfig): PresenceConfig | null {
  if (Object.keys(value).some((key) => key !== 'required') || !Array.isArray(value.required))
    return null
  if (
    !value.required.every((item: unknown) => {
      if (!item || typeof item !== 'object' || Array.isArray(item)) return false
      const row = item as Record<string, unknown>
      return (
        Object.keys(row).every((key) => ['category_id', 'quantity'].includes(key)) &&
        typeof row.category_id === 'string' &&
        typeof row.quantity === 'number' &&
        Number.isFinite(row.quantity)
      )
    })
  )
    return null
  return JSON.parse(JSON.stringify(value)) as PresenceConfig
}

export function configurationError(
  config: PresenceConfig,
  categories: DetectionCategory[],
): string {
  if (!config.required.length || config.required.length > 64) return '请选择 1～64 个必装类别。'
  const identifiers = config.required.map((item) => item.category_id)
  if (new Set(identifiers).size !== identifiers.length) return '必装类别不能重复。'
  for (const item of config.required) {
    if (!categories.some((category) => category.id === item.category_id))
      return '必装清单包含当前模型没有的类别，请重新选择。'
    if (!Number.isInteger(item.quantity) || item.quantity < 1 || item.quantity > 1000)
      return '必装数量须为 1～1000 的整数。'
  }
  return ''
}

export interface PresenceCheck {
  category_id: string
  name: string
  required: number
  detected: number
  missing: number
}

export function readChecks(value: unknown): PresenceCheck[] | null {
  if (!Array.isArray(value) || !value.length || value.length > 64) return null
  const identifiers = new Set<string>()
  for (const item of value) {
    if (!item || typeof item !== 'object' || Array.isArray(item)) return null
    const row = item as Record<string, unknown>
    if (
      typeof row.category_id !== 'string' ||
      typeof row.name !== 'string' ||
      identifiers.has(row.category_id) ||
      !['required', 'detected', 'missing'].every(
        (key) =>
          typeof row[key] === 'number' &&
          Number.isInteger(row[key]) &&
          row[key] >= 0 &&
          row[key] <= 1000,
      ) ||
      Number(row.required) < 1 ||
      row.missing !== Math.max(0, Number(row.required) - Number(row.detected))
    )
      return null
    identifiers.add(row.category_id)
  }
  return value as PresenceCheck[]
}
