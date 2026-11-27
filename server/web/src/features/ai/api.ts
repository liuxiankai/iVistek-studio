import type { Box } from '../annotations/api'
export interface AISettings {
  revision: number
  enabled: boolean
  base_url: string
  model: string
  daily_requests: number
  max_output_tokens: number
  has_key: boolean
}
export interface ReferenceProfile {
  revision: number
  instructions: string
  references: { id: string; kind: 'example' | 'counterexample'; note: string }[]
}
export interface AIItem {
  id: string
  image_id: string
  filename: string
  width: number
  height: number
  revision: number
  state: string
  error: string
  attempts: number
  reviewed: boolean
  result: {
    boxes?: Box[]
    outcome?: string
    note?: string
    usage?: { prompt_tokens: number | null; completion_tokens: number | null }
  }
}
export interface AIJob {
  id: string
  state: string
  model: string
  base_url: string
  items: AIItem[]
  stale_categories?: string[]
}
export interface JobSummary {
  id: string
  state: string
  created_at: string
  total: number
  completed: number
}
export const aiStates: Record<string, string> = {
  queued: '排队中',
  running: '处理中',
  succeeded: '已生成',
  partial: '部分完成',
  failed: '失败',
  cancelled: '已取消',
  interrupted: '已中断',
}
