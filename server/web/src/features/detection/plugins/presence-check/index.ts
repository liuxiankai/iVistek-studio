import { markRaw } from 'vue'
import type { SceneUI } from '../contract'
import Configuration from './Configuration.vue'
import Result from './Result.vue'
import { readConfiguration, configurationError, readChecks } from './configuration'

export const presenceCheckUI: SceneUI = {
  id: 'presence_check',
  apiVersions: [3],
  configVersions: [1],
  resultVersions: [1],
  tasks: ['detect'],
  needsCategories: true,
  configurationTitle: '必装零件清单',
  configurationComponent: markRaw(Configuration),
  resultComponent: markRaw(Result),
  defaults: () => ({ required: [] }),
  readConfig: (value) => {
    const config = readConfiguration(value)
    return config ? { ...config } : null
  },
  validate: (value, context) => {
    const config = readConfiguration(value)
    return config ? configurationError(config, context.categories) : '必装清单格式无效。'
  },
  acceptsResult: (scene) => {
    const checks = readChecks(scene.details?.checks)
    if (!checks || typeof scene.details?.complete_observation !== 'boolean') return false
    const complete = checks.every((item) => item.missing === 0)
    return (
      checks.every((item) => scene.counts[item.category_id] === item.detected) &&
      (scene.terminal
        ? scene.outcome === 'pass'
          ? complete
          : scene.outcome === 'fail' && !complete && scene.details.complete_observation
        : scene.outcome === (complete ? 'pass' : 'incomplete'))
    )
  },
  note: '按必装清单保留本轮已检测零件；正常结束时输出合格或漏装，不判断位置、顺序和拆除。',
  waitingMessage: '等待有效画面，尚未开始记录必装零件。',
  emptyMessage: '本轮没有可用于齐套检查的检测结果，请查看结束原因。',
}
