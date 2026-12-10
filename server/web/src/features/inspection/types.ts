import type { Workflow } from './workflow'
export type Mode = 'single' | 'continuous'
export type Operator = 'eq' | 'ge' | 'le'
export interface Condition {
  reason: string
  model_id: string
  category: string
  region: string
  confidence: number
  operator: Operator
  expected: number
}
export interface Rule {
  name: string
  match: 'any' | 'all'
  hold: boolean
  conditions: Condition[]
}
export interface Definition {
  workflow?: Workflow | null
  name: string
  mode: Mode
  rules: Rule[]
  device_models: string[]
  reference_check?: ReferenceCheck | null
}
export interface Model {
  id: string
  name: string
  project_id: string
  project_name: string
  classes: string[]
  class_descriptions?: Record<string, string>
}
export function partLabel(model: Model | undefined, category: string) {
  const description = model?.class_descriptions?.[category]?.trim()
  return description && description !== category ? category + ' · ' + description : category
}
export interface Rect {
  x: number
  y: number
  width: number
  height: number
}
export type Regions = Record<string, Rect>
export interface ReferenceSample {
  region: Rect
  frame_width: number
  frame_height: number
  thumbnail: string
}
export interface ReferenceCheck {
  sample: ReferenceSample | null
  min_similarity: number
  max_shift: number
}
export function referenceThresholdError(check?: ReferenceCheck | null): string {
  if (!check) return ''
  const { min_similarity, max_shift } = check
  if (!Number.isInteger(min_similarity) || min_similarity < 50 || min_similarity > 100)
    return '最低相似度须为 50 到 100 之间的整数'
  if (!Number.isInteger(max_shift) || max_shift < 0 || max_shift > 40)
    return '允许偏移须为 0 到 40 之间的整数'
  return ''
}
export interface Box extends Rect {
  counted: boolean
  category: string
  confidence: number
  model_id: string
}
export interface Template {
  id: string
  revision: number
  definition: Definition
  updated_at: string
}
export interface Draft {
  name: string
  definition: Definition
  camera_id: string
  regions: Regions
  sample_fps: number
}
export interface Application {
  id: string
  revision: number
  published: number
  has_releases: boolean
  draft: Draft
}
export interface Device {
  id: string
  name: string
  online: boolean
  seen: number
  device_inference: boolean
  report: {
    cpu_percent?: number
    memory_total?: number
    memory_used?: number
    gpus?: {
      name: string
      utilization: number | null
      used_mib: number | null
      total_mib: number | null
    }[]
    applied?: Record<string, number>
  }
  cameras: { id: string; name: string }[]
  applications: Application[]
}
export interface Directory {
  models: Model[]
  templates: Template[]
  devices: Device[]
}
export interface Observation {
  reason: string
  actual: number
  expected: number
  operator: Operator
  passed: boolean
  unit?: '' | '%'
}
export interface Result {
  request_id: string
  version: number
  frame: number
  state: 'open' | 'finished' | 'failed'
  passed?: boolean | null
  error?: string
  boxes?: Box[]
  items?: {
    node_id?: string
    name: string
    frame: number
    passed: boolean
    observations: Observation[]
    match_region?: Rect | null
  }[]
}
export const operators = { eq: '等于', ge: '至少', le: '至多' }
export const modes = { single: '单帧检测', continuous: '连续检测' }
export const presets = [
  {
    key: 'assembly',
    name: '错漏装检查',
    detail: '在一件工件的装配过程中，累计确认各个安装位。',
    mode: 'continuous',
  },
  {
    key: 'label',
    name: '贴标检查',
    detail: '对照合格样图，检查标签外观和位置偏差。',
    mode: 'single',
  },
  {
    key: 'count',
    name: '数量检查',
    detail: '统计区域内的目标，并与期望数量比较。',
    mode: 'single',
  },
] as const
export function regionNames(definition: Definition) {
  if (definition.workflow)
    return [
      ...new Set(
        definition.workflow.nodes.flatMap((n) =>
          n.kind === 'count' && n.region ? [n.region] : [],
        ),
      ),
    ]
  return [
    ...new Set(
      definition.rules.flatMap((r) => r.conditions.map((c) => c.region.trim())).filter(Boolean),
    ),
  ]
}

export function observationText(o: Observation) {
  const unit = o.unit ?? ''
  return (
    o.reason +
    ' · 实测 ' +
    o.actual +
    unit +
    '，要求' +
    operators[o.operator] +
    ' ' +
    o.expected +
    unit
  )
}
