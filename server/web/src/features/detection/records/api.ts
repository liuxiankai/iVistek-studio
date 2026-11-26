import type { Judgment } from '../api'

export function recordTime(value: string): string {
  const date = new Date(value)
  return Number.isFinite(date.getTime())
    ? date.toLocaleString('zh-CN', { hour12: false })
    : '未记录'
}

export interface RecordSummary {
  id: string
  app_id: string
  app_name: string
  station_id: string
  station_name: string
  product_id: string
  plan_name: string
  state: string
  end_reason: string
  error?: string
  created_at: string
  ended_at: string
  processed: number
  evidence_saved: number
  judgment: Judgment
}
export interface Evidence {
  id: number
  sequence: number
  reason: string
  outcome: string
  message: string
  created_at: string
  has_image: boolean
}
export interface EvidencePage {
  items: Evidence[]
  total: number
  saved: number
  page: number
  page_size: number
}
export interface RecordPolicy {
  revision: number
  enabled: boolean
  save_images: boolean
  retention_days: number
  max_storage_mb: number
  max_per_session: number
  interval_seconds: number
  used_bytes: number
  event_count: number
}
export const reasonLabels: Record<string, string> = {
  first: '首次观测',
  final: '最终判定',
  judgment: '判定变化',
  scene: '场景变化抽样',
}
export const outcomeLabels: Record<string, string> = {
  observed: '仅观测',
  incomplete: '待确认',
  pass: '符合要求',
  fail: '不符合要求',
  unknown: '暂无判定',
}
