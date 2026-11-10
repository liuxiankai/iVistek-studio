import { markRaw } from 'vue'
import type { SceneUI } from '../contract'
import Configuration from './Configuration.vue'
import Result from './Result.vue'
import { defaults, readConfiguration, configurationError } from './configuration'

export const quantityCheckUI: SceneUI = {
  id: 'quantity_check',
  apiVersions: [2],
  configVersions: [1],
  resultVersions: [1],
  tasks: ['detect'],
  needsCategories: true,
  configurationTitle: '数量检查规则',
  configurationComponent: markRaw(Configuration),
  resultComponent: markRaw(Result),
  defaults: () => ({ ...defaults() }),
  readConfig: (value) => {
    const config = readConfiguration(value)
    return config ? { ...config } : null
  },
  validate: (value, context) => {
    const config = readConfiguration(value)
    return config ? configurationError(config, context.categories) : '数量检查配置格式无效。'
  },
  acceptsResult: (scene) => {
    const details = scene.details
    return (
      !!details &&
      ['continuous', 'until_decision'].includes(String(details.mode)) &&
      ['confirm_hits', 'confirm_frames'].every(
        (key) =>
          typeof details[key] === 'number' &&
          Number.isInteger(details[key]) &&
          Number(details[key]) >= 0,
      ) &&
      Array.isArray(details.checks) &&
      details.checks.length > 0 &&
      details.checks.every((value: unknown) => {
        if (!value || typeof value !== 'object' || Array.isArray(value)) return false
        const row = value as Record<string, unknown>
        return (
          typeof row.category_id === 'string' &&
          typeof row.name === 'string' &&
          typeof row.matched === 'boolean' &&
          ['minimum', 'maximum', 'count'].every(
            (key) =>
              typeof row[key] === 'number' && Number.isInteger(row[key]) && Number(row[key]) >= 0,
          )
        )
      })
    )
  },
  note: '数量检查只判断配置类别的数量范围，不推断安装位置、遮挡关系或未训练缺陷。',
  waitingMessage: '等待新的数量观测。画面失效时撤销实时判定。',
  emptyMessage: '本次会话没有可展示的数量检查记录。',
}
