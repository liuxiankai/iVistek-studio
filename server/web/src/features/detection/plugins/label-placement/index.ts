import { markRaw } from 'vue'
import type { SceneUI } from '../contract'
import { checks, object } from '../image-inspection'
import Configuration from './Configuration.vue'
import Result from './Result.vue'

const defaults = () => ({
  search: { x: 0.52, y: 0.43, width: 0.34, height: 0.39 },
  allowed: { x: 0.56, y: 0.5, width: 0.26, height: 0.275 },
  angle_tolerance: 5,
  reference_angle: 0,
  offset_tolerance: 0.2,
  min_area_ratio: 0.12,
})
function valid(value: Record<string, unknown>): boolean {
  const expected = defaults()
  if (
    Object.keys(value).length !== Object.keys(expected).length ||
    Object.keys(value).some((k) => !(k in expected))
  )
    return false
  for (const key of ['search', 'allowed']) {
    const r = value[key]
    if (
      !object(r) ||
      Object.keys(r).length !== 4 ||
      !['x', 'y', 'width', 'height'].every((k) => typeof r[k] === 'number' && Number.isFinite(r[k]))
    )
      return false
    const { x, y, width, height } = r as { x: number; y: number; width: number; height: number }
    if (x < 0 || y < 0 || width <= 0 || height <= 0 || x + width > 1 || y + height > 1) return false
  }
  const s = value.search as ReturnType<typeof defaults>['search'],
    a = value.allowed as typeof s
  if (a.x < s.x || a.y < s.y || a.x + a.width > s.x + s.width || a.y + a.height > s.y + s.height)
    return false
  return Object.entries({
    angle_tolerance: [0, 45],
    reference_angle: [-90, 90],
    offset_tolerance: [0, 0.5],
    min_area_ratio: [0.001, 0.999],
  }).every(([key, range]) => {
    const n = value[key]
    return typeof n === 'number' && Number.isFinite(n) && n >= range[0]! && n <= range[1]!
  })
}
export const labelPlacementUI: SceneUI = {
  id: 'label_placement',
  apiVersions: [4],
  configVersions: [1],
  resultVersions: [1],
  tasks: ['image'],
  needsCategories: false,
  configurationTitle: '贴标检查规则',
  configurationComponent: markRaw(Configuration),
  resultComponent: markRaw(Result),
  defaults,
  readConfig: (value) => (valid(value) ? structuredClone(value) : null),
  validate: (value) => (valid(value) ? '' : '请检查区域与阈值；搜索区域必须包含允许贴标区域。'),
  acceptsResult: (scene) => !!scene.details && checks(scene.details.checks) !== null,
  note: '检测对象应保持固定位置，区域和容差按实际要求设置。',
  waitingMessage: '等待工位图像，检查标签是否存在、贴歪或贴偏。',
  emptyMessage: '本次检测没有可展示的贴标检查结果。',
}
