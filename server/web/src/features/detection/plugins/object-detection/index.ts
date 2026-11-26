import type { SceneUI } from '../contract'
import Result from './Result.vue'

export const objectDetectionUI: SceneUI = {
  id: 'object_detection',
  apiVersions: [2, 3],
  configVersions: [1],
  resultVersions: [1, 2, 3],
  tasks: ['detect'],
  needsCategories: false,
  defaultForNewApplication: true,
  configurationTitle: '目标检测规则',
  resultComponent: Result,
  renderWithoutResult: true,
  defaults: () => ({}),
  readConfig: (value) => (Object.keys(value).length === 0 ? {} : null),
  validate: (value) => (Object.keys(value).length === 0 ? '' : '通用目标检测不接受额外场景配置。'),
  acceptsResult: () => true,
  note: '模型全部类别各需检测到一次；检测到即保留，新一轮清空。正常结束时保存 OK / NG 最终结果。',
  waitingMessage: '',
  emptyMessage: '',
}
