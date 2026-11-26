import type { PlanInput, Plugin } from './api'
import { sceneUIRegistry } from './plugins/registry'

export function planInput(plan: PlanInput): PlanInput {
  const {
    id,
    name,
    project_id,
    source_id,
    inspection_item,
    match,
    model_id,
    plugin_id,
    plugin_config,
    confidence,
    image_size,
    device,
  } = plan
  return {
    id,
    name,
    project_id,
    source_id,
    inspection_item,
    match,
    model_id,
    plugin_id,
    plugin_config,
    confidence,
    image_size,
    device,
  }
}

export function newPlan(plugins: Plugin[], index: number): PlanInput {
  return {
    id: crypto.randomUUID().replaceAll('-', ''),
    name: `方案 ${index}`,
    project_id: '',
    source_id: '',
    inspection_item: `item_${index}`,
    match: {},
    model_id: '',
    plugin_id: sceneUIRegistry.defaultPlugin(plugins, 'detect'),
    plugin_config: {},
    confidence: 0.25,
    image_size: 640,
    device: 'auto',
  }
}

export function routeError(plans: PlanInput[]): string {
  for (const [index, plan] of plans.entries()) {
    if (!plan.name.trim() || !/^[A-Za-z0-9_.-]{1,60}$/.test(plan.inspection_item))
      return '请填写方案名称和有效的检测项编号。'
    for (const other of plans.slice(0, index)) {
      if (
        plan.inspection_item === other.inspection_item &&
        !Object.entries(plan.match).some(
          ([key, value]) => key in other.match && other.match[key] !== value,
        )
      )
        return `方案「${plan.name}」与「${other.name}」匹配条件重叠。`
    }
  }
  return ''
}
