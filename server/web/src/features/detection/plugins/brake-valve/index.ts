import { markRaw } from 'vue'
import type { SceneUI } from '../contract'
import Configuration from './Configuration.vue'
import AssemblyResult from './AssemblyResult.vue'
import { defaults, readConfiguration, configurationError } from './brakeValve'

const object = (value: unknown): value is Record<string, unknown> =>
  !!value && typeof value === 'object' && !Array.isArray(value)

function acceptsResult(scene: Parameters<SceneUI['acceptsResult']>[0]): boolean {
  const details = scene.details
  return (
    !!details &&
    details.kind === 'brake_valve' &&
    (details.mode === undefined ||
      ['until_decision', 'continuous'].includes(String(details.mode))) &&
    typeof details.step_name === 'string' &&
    ['confirm_hits', 'confirm_frames', 'elapsed_seconds', 'timeout_seconds'].every(
      (key) => typeof details[key] === 'number' && Number.isFinite(details[key]),
    ) &&
    Array.isArray(details.parts) &&
    details.parts.length > 0 &&
    details.parts.every(
      (part: unknown) =>
        object(part) &&
        typeof part.id === 'string' &&
        typeof part.name === 'string' &&
        typeof part.confirmed === 'boolean' &&
        (details.mode === undefined ||
          (typeof part.direct_hits === 'number' &&
            Number.isInteger(part.direct_hits) &&
            part.direct_hits >= 0 &&
            (part.confirmed_sequence === null ||
              (typeof part.confirmed_sequence === 'number' &&
                Number.isInteger(part.confirmed_sequence) &&
                part.confirmed_sequence >= 0)) &&
            ['', 'empty', 'gap', 'truncated'].includes(String(part.revoked_reason)))) &&
        typeof part.state === 'string' &&
        ['visible', 'covered', 'unconfirmed', 'empty', 'pending'].includes(part.state),
    ) &&
    Array.isArray(details.completed) &&
    details.completed.every(
      (step: unknown) =>
        object(step) &&
        typeof step.id === 'string' &&
        typeof step.name === 'string' &&
        typeof step.sequence === 'number' &&
        Number.isFinite(step.sequence),
    )
  )
}

export const brakeValveUI: SceneUI = {
  id: 'brake_valve',
  apiVersions: [2],
  configVersions: [2],
  resultVersions: [1, 2],
  tasks: ['detect'],
  needsCategories: true,
  configurationTitle: '装配检查规则',
  configurationComponent: markRaw(Configuration),
  resultComponent: markRaw(AssemblyResult),
  defaults: () => ({ ...defaults() }),
  readConfig: (value) => {
    const parsed = readConfiguration(value)
    return parsed ? { ...parsed } : null
  },
  validate: (value, context) => {
    const parsed = readConfiguration(value)
    return parsed ? configurationError(parsed, context.categories) : '装配配置格式无效。'
  },
  acceptsResult,
  note: '一次会话对应一件产品。持续检查不会自动结束，下一件产品需发起新的检测请求。',
  waitingMessage: '等待有效装配观测。实时结果过期或画面中断时，不显示上一帧的装配状态。',
  emptyMessage: '本次会话未产生可展示的装配判定。',
}
