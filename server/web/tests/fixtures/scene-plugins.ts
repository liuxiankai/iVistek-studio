import type { Plugin } from '../../src/features/detection/api'

export const detectionPlugin: Plugin = {
  id: 'object_detection', name: '通用目标检测', version: '1.1.0',
  description: '按帧识别，不作合格判定。', tasks: ['detect'],
  api_version: 2, config_version: 1, result_version: 1,
  capabilities: { inputs: ['detections'], stateful: false, can_complete: false },
}
export const brakeValvePlugin: Plugin = {
  ...detectionPlugin, id: 'brake_valve', name: '制动阀错漏装', description: '按安装步骤检查',
  capabilities: { inputs: ['detections'], stateful: true, can_complete: true },
}
