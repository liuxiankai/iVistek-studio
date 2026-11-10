import type { DetectionCategory } from '../../api'

export interface AssemblyPart {
  id: string
  name: string
  category_id: string
  box: [number, number, number, number]
  empty_category_id: string | null
}
export interface AssemblyStep {
  id: string
  name: string
  required: string[]
  forbidden: string[]
  timeout_seconds: number
}
export interface AssemblyConfig {
  mode: 'until_decision' | 'continuous'
  parts: AssemblyPart[]
  steps: AssemblyStep[]
  covers: { covering: string; covered: string }[]
  confirm_frames: number
  max_gap_seconds: number
  confidence: number
  position_iou: number
  cover_fraction: number
}
export function defaults(): AssemblyConfig {
  return {
    mode: 'until_decision',
    parts: [],
    steps: [],
    covers: [],
    confirm_frames: 3,
    max_gap_seconds: 2,
    confidence: 0.7,
    position_iou: 0.5,
    cover_fraction: 0.6,
  }
}
export function readConfiguration(value: Record<string, unknown>): AssemblyConfig | null {
  const object = (item: unknown): item is Record<string, unknown> =>
    !!item && typeof item === 'object' && !Array.isArray(item)
  const strings = (item: unknown): item is string[] =>
    Array.isArray(item) && item.every((entry) => typeof entry === 'string')
  const known = (item: Record<string, unknown>, keys: string[]) =>
    Object.keys(item).every((key) => keys.includes(key))
  if (!known(value, Object.keys(defaults()))) return null
  if (!['until_decision', 'continuous'].includes(String(value.mode))) return null
  if (!Array.isArray(value.parts) || !Array.isArray(value.steps) || !Array.isArray(value.covers))
    return null
  if (
    !value.parts.every(
      (item) =>
        object(item) &&
        known(item, ['id', 'name', 'category_id', 'box', 'empty_category_id']) &&
        typeof item.id === 'string' &&
        typeof item.name === 'string' &&
        typeof item.category_id === 'string' &&
        (item.empty_category_id === null || typeof item.empty_category_id === 'string') &&
        Array.isArray(item.box) &&
        item.box.length === 4 &&
        item.box.every((number) => typeof number === 'number'),
    )
  )
    return null
  if (
    !value.steps.every(
      (item) =>
        object(item) &&
        known(item, ['id', 'name', 'required', 'forbidden', 'timeout_seconds']) &&
        typeof item.id === 'string' &&
        typeof item.name === 'string' &&
        strings(item.required) &&
        strings(item.forbidden) &&
        typeof item.timeout_seconds === 'number',
    )
  )
    return null
  if (
    !value.covers.every(
      (item) =>
        object(item) &&
        known(item, ['covering', 'covered']) &&
        typeof item.covering === 'string' &&
        typeof item.covered === 'string',
    )
  )
    return null
  if (
    !['confirm_frames', 'max_gap_seconds', 'confidence', 'position_iou', 'cover_fraction'].every(
      (key) => typeof value[key] === 'number',
    )
  )
    return null
  return JSON.parse(JSON.stringify(value)) as AssemblyConfig
}
export function configurationError(
  config: AssemblyConfig,
  categories: DetectionCategory[],
): string {
  const within = (value: number, min: number, max: number) =>
    Number.isFinite(value) && value >= min && value <= max
  if (
    !Number.isInteger(config.confirm_frames) ||
    !within(config.confirm_frames, 2, 30) ||
    !within(config.max_gap_seconds, 0.2, 10) ||
    !within(config.confidence, 0.1, 1) ||
    !within(config.position_iou, 0.3, 0.95) ||
    !within(config.cover_fraction, 0.3, 1)
  )
    return '请填写有效的连续确认、置信度、位置匹配和帧间隔参数。'
  if (
    config.steps.some(
      (step) => !Number.isInteger(step.timeout_seconds) || !within(step.timeout_seconds, 5, 600),
    )
  )
    return '每个步骤时限须为 5～600 秒的整数。'
  if (!config.parts.length || !config.steps.length) return '请添加零件并分配安装步骤。'
  const ids = new Set(categories.map((item) => item.id))
  if (
    config.parts.some(
      (part) =>
        !part.name.trim() ||
        !ids.has(part.category_id) ||
        (part.empty_category_id && !ids.has(part.empty_category_id)),
    )
  )
    return '请填写零件名称，并选择当前模型中的类别。'
  if (
    config.parts.some(
      (part) =>
        part.box.some((value) => !Number.isFinite(value)) ||
        part.box[0] < 0 ||
        part.box[1] < 0 ||
        part.box[2] <= 0 ||
        part.box[3] <= 0 ||
        part.box[0] + part.box[2] > 1.000000001 ||
        part.box[1] + part.box[3] > 1.000000001,
    )
  )
    return '请为每个零件标定有效安装位置。'
  const assigned = config.steps.flatMap((step) => step.required)
  if (
    new Set(assigned).size !== assigned.length ||
    assigned.length !== config.parts.length ||
    config.parts.some((part) => !assigned.includes(part.id))
  )
    return '每个零件位置须且只能分配到一个安装步骤。'
  if (config.steps.some((step) => !step.name.trim() || !step.required.length))
    return '请填写步骤名称，并选择本步骤新增零件。'
  if (config.covers.some((edge) => !edge.covering || !edge.covered)) return '请选择完整的覆盖关系。'
  const order = new Map(
    config.steps.flatMap((step, index) => step.required.map((id) => [id, index] as const)),
  )
  if (
    config.covers.some(
      (edge) => (order.get(edge.covering) ?? -1) <= (order.get(edge.covered) ?? -1),
    )
  )
    return '覆盖件必须在被覆盖零件之后的步骤安装，请检查步骤顺序。'
  if (
    new Set(config.covers.map((edge) => `${edge.covering}/${edge.covered}`)).size !==
    config.covers.length
  )
    return '覆盖关系不能重复。'
  const cumulative = new Set<string>()
  for (const step of config.steps) {
    for (const id of step.required) {
      const part = config.parts.find((item) => item.id === id)
      if (part) cumulative.add(part.category_id)
    }
    if (step.forbidden.some((id) => !ids.has(id) || cumulative.has(id)))
      return '禁止类别须属于当前模型，且不能与当前及已完成步骤的必装类别冲突。'
  }
  if (
    config.parts.some(
      (part) =>
        part.empty_category_id &&
        config.parts.some((item) => item.category_id === part.empty_category_id),
    )
  )
    return '空位类别不能同时作为必装零件类别。'
  return ''
}
