import type { SceneUI } from '../contract'

export const objectDetectionUI: SceneUI = {
  id: 'object_detection',
  apiVersions: [2],
  configVersions: [1],
  resultVersions: [1],
  tasks: ['detect'],
  needsCategories: false,
  defaultForNewApplication: true,
  configurationTitle: '目标检测规则',
  defaults: () => ({}),
  readConfig: (value) => (Object.keys(value).length === 0 ? {} : null),
  validate: (value) => (Object.keys(value).length === 0 ? '' : '通用目标检测不接受额外场景配置。'),
  acceptsResult: () => true,
  note: '通用检测只报告识别结果，不作装配合格判定。',
  waitingMessage: '',
  emptyMessage: '',
}
