import {
  Boxes,
  Combine,
  Flag,
  GitMerge,
  Hash,
  Image,
  ListChecks,
  ScanLine,
  ShieldCheck,
} from 'lucide-react'
import type { Definition, Model, Operator, ReferenceCheck } from './types'

export const blocks = {
  input: { label: '图像输入', group: '输入与输出', icon: Image, color: 'blue' },
  output: { label: '返回结果', group: '输入与输出', icon: Flag, color: 'blue' },
  detect: { label: '目标检测', group: '视觉检测', icon: Boxes, color: 'purple' },
  reference: { label: '基准图比对', group: '视觉检测', icon: ScanLine, color: 'green' },
  count: { label: '数量判断', group: '判断逻辑', icon: Hash, color: 'amber' },
  kit: { label: '零件齐套检查', group: '判断逻辑', icon: ListChecks, color: 'amber' },
  all: { label: '全部通过', group: '判断逻辑', icon: Combine, color: 'amber' },
  any: { label: '任一通过', group: '判断逻辑', icon: GitMerge, color: 'amber' },
  hold: { label: '本件内保持', group: '判断逻辑', icon: ShieldCheck, color: 'amber' },
} as const
export type Kind = keyof typeof blocks
export const kinds = Object.keys(blocks) as Kind[]
export interface Point {
  x: number
  y: number
}
interface Base extends Point {
  id: string
  name: string
}
export type InspectorNode = Base &
  (
    | { kind: 'input' | 'output' | 'all' | 'any' | 'hold' }
    | {
        kind: 'detect'
        model_id: string | null
        confidence: number
        compute: 'platform' | 'device'
      }
    | { kind: 'count'; category: string; region: string; expected: number; operator: Operator }
    | { kind: 'kit'; parts: { category: string; expected: number }[] }
    | ({ kind: 'reference' } & ReferenceCheck)
  )
export interface Link {
  source: string
  target: string
}
export interface Workflow {
  version: 1
  nodes: InspectorNode[]
  edges: Link[]
}
export type WorkflowDefinition = Definition & { workflow: Workflow }
export interface Issue {
  node: string
  message: string
}
export const linkId = (e: Link) => e.source + ':' + e.target
export function blankWorkflow(name = '未命名模板'): WorkflowDefinition {
  return {
    name,
    mode: 'single',
    device_models: [],
    rules: [],
    workflow: { version: 1, nodes: [], edges: [] },
  }
}
export function makeNode(kind: Kind, point: Point): InspectorNode {
  const base = { id: crypto.randomUUID(), name: blocks[kind].label, ...point }
  if (kind === 'detect')
    return { ...base, kind, model_id: null, confidence: 0.25, compute: 'platform' }
  if (kind === 'count')
    return { ...base, kind, category: '', region: '', operator: 'eq', expected: 1 }
  if (kind === 'kit') return { ...base, kind, parts: [] }
  if (kind === 'reference') return { ...base, kind, sample: null, min_similarity: 85, max_shift: 8 }
  return { ...base, kind }
}
export function accepts(source: Kind, target: Kind) {
  if (source === 'input') return target === 'detect' || target === 'reference'
  if (source === 'detect') return target === 'count' || target === 'kit'
  return (
    source !== 'output' &&
    (target === 'all' || target === 'any' || target === 'hold' || target === 'output')
  )
}
export function canLink(graph: Workflow, edge: Link) {
  const from = graph.nodes.find((n) => n.id === edge.source),
    to = graph.nodes.find((n) => n.id === edge.target)
  if (!from || !to || !accepts(from.kind, to.kind)) return false
  if (
    graph.edges.some(
      (e) =>
        e.target === to.id && (e.source === from.id || !['all', 'any', 'output'].includes(to.kind)),
    )
  )
    return false
  const pending = [to.id],
    seen = new Set<string>()
  while (pending.length) {
    const id = pending.pop()!
    if (id === from.id) return false
    if (seen.has(id)) continue
    seen.add(id)
    for (const e of graph.edges) if (e.source === id) pending.push(e.target)
  }
  return true
}
export function incomingDetector(graph: Workflow, target: string) {
  const id = graph.edges.find((e) => e.target === target)?.source
  const source = graph.nodes.find((n) => n.id === id)
  return source?.kind === 'detect' ? source : undefined
}
export function presetWorkflow(key: string, models: Model[]): WorkflowDefinition {
  const assembly = key === 'assembly',
    label = key === 'label'
  const def = blankWorkflow(label ? '贴标检查' : assembly ? '错漏装检查' : '数量检查')
  def.mode = assembly ? 'continuous' : 'single'
  const nodes = def.workflow.nodes
  const sequence: Kind[] = label
    ? ['input', 'reference', 'output']
    : assembly
      ? ['input', 'detect', 'kit', 'output']
      : ['input', 'detect', 'count', 'output']
  for (const [i, kind] of sequence.entries()) {
    const n = makeNode(kind, { x: 0, y: i * 100 })
    if (n.kind === 'detect') n.model_id = models[0]?.id || null
    if (n.kind === 'kit')
      n.parts = (models[0]?.classes ?? []).map((category) => ({ category, expected: 1 }))
    if (n.kind === 'count') {
      n.name = '数量符合要求'
      n.category = models[0]?.classes[0] || ''
    }
    if (i) def.workflow.edges.push({ source: nodes[i - 1].id, target: n.id })
    nodes.push(n)
  }
  return def
}

/** Keep stored template and released application revisions immutable while editing a copy. */
export function editableDefinition(source: Definition): WorkflowDefinition {
  if (source.workflow) return JSON.parse(JSON.stringify(source)) as WorkflowDefinition
  const def = blankWorkflow(source.name),
    graph = def.workflow
  def.mode = source.mode
  const add = (kind: Kind, x: number, y: number, parents: InspectorNode[] = []) => {
    const node = makeNode(kind, { x, y })
    graph.nodes.push(node)
    for (const p of parents) graph.edges.push({ source: p.id, target: node.id })
    return node
  }
  const input = add('input', 0, 0),
    ends: InspectorNode[] = []
  if (source.reference_check) {
    const n = add('reference', 0, 100, [input])
    Object.assign(n, JSON.parse(JSON.stringify(source.reference_check)))
    ends.push(n)
  }
  let x = 0
  for (const rule of source.rules) {
    const checks: InspectorNode[] = []
    for (const c of rule.conditions) {
      const d = add('detect', x, 100, [input])
      Object.assign(d, {
        model_id: c.model_id || null,
        confidence: c.confidence,
        compute: source.device_models.includes(c.model_id) ? 'device' : 'platform',
      })
      const n = add('count', x, 200, [d])
      Object.assign(n, {
        name: c.reason,
        category: c.category,
        region: c.region,
        operator: c.operator,
        expected: c.expected,
      })
      checks.push(n)
      x += 225
    }
    const center = (checks[0].x + checks[checks.length - 1].x) / 2
    let result = checks.length === 1 ? checks[0] : add(rule.match, center, 300, checks)
    if (rule.hold) result = add('hold', center, result.y + 100, [result])
    else if (checks.length === 1 && result.name !== rule.name)
      result = add('all', center, result.y + 100, [result])
    result.name = rule.name
    ends.push(result)
  }
  if (ends.length) {
    input.x = (ends[0].x + ends[ends.length - 1].x) / 2
    add('output', input.x, Math.max(...ends.map((n) => n.y)) + 100, ends)
  }
  return def
}
