import type { Category, DataImage, Page } from '../projects/api'

export interface ValidationOptions {
  request_id: string
  name: string
  model_id: string
  dataset_id: string
  split: 'val' | 'test'
  confidence: number
  match_iou: number
  image_size: number
  device: string
}
export interface Metrics {
  tp: number
  fp: number
  fn: number
  precision: number | null
  recall: number | null
  f1: number | null
}
export type EvaluationCategory = Pick<Category, 'id' | 'name' | 'description' | 'color'>
export interface ValidationRun {
  id: string
  project_id: string
  name: string
  model_id: string
  dataset_id: string
  state: string
  total: number
  completed: number
  cancel_requested: boolean
  error: string
  created_at: string
  options: ValidationOptions
  context: {
    model_name: string
    dataset_name: string
    categories: EvaluationCategory[]
    warnings: string[]
    training_overlap: number
  }
  report: Metrics & { categories: (EvaluationCategory & Metrics)[] }
}
export interface ResultCard {
  image_id: string
  filename: string
  tp: number
  fp: number
  fn: number
  limit_reached: boolean
}
export interface ResultBox {
  id: string
  category_id: string
  x: number
  y: number
  width: number
  height: number
  confidence: number | null
  status: 'tp' | 'fp' | 'fn'
}
export interface ImageResult {
  image_id: string
  filename: string
  width: number
  height: number
  truth: ResultBox[]
  predictions: ResultBox[]
  elapsed_ms: number
  limit_reached: boolean
}
export const validationStates: Record<string, string> = {
  queued: '等待验证',
  running: '验证中',
  succeeded: '已完成',
  failed: '失败',
  cancelled: '已取消',
}
export const finished = new Set(['succeeded', 'failed', 'cancelled'])
export interface ComparisonCard {
  image_id: string
  filename: string
  candidate: Pick<Metrics, 'tp' | 'fp' | 'fn'>
  baseline: Pick<Metrics, 'tp' | 'fp' | 'fn'>
}
export interface Comparison {
  candidate: ValidationRun
  baseline: ValidationRun
  changes: { total: number; fewer: number; more: number; equal: number; limited: number }
  warnings: string[]
  images: Page<ComparisonCard>
}
export interface ReviewImage extends DataImage {
  review: {
    run_id: string
    run_name: string
    model_name: string
    dataset_name: string
    status: 'pending' | 'confirmed' | 'corrected'
    stale: boolean
    version: number
    annotation_revision: number
    source_revision: number
    note: string
    fp: number
    fn: number
    updated_at: string
  }
}
export interface ReviewPage extends Page<ReviewImage> {
  counts: { total: number; pending: number; resolved: number }
}
export const reviewLabels = { pending: '待复核', confirmed: '标注无误', corrected: '标注已修正' }
export const percent = (value: number | null) =>
  value === null ? '—' : `${(value * 100).toFixed(1)}%`
