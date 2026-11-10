import type { Box } from '../annotations/api'
import type { Category, DataImage } from '../projects/api'

export interface DatasetOptions {
  base_version_id: string | null
  batch_ids: string[]
  train_percent: number
  val_percent: number
  test_percent: number
  seed: number
}
export interface DatasetReport {
  total: number
  objects: number
  empty_images: number
  excluded: number
  groups: number
  splits: Record<'train' | 'val' | 'test', number>
  categories: (Pick<Category, 'id' | 'name' | 'description' | 'color'> & {
    class_index: number
    train: number
    val: number
    test: number
  })[]
  changes: {
    added: number
    changed: number
    retained: number
    evaluation_changed: number
    evaluation_added: number
    categories_added: number
    categories_changed: number
  }
  errors: string[]
  warnings: string[]
}
export interface DatasetPreview {
  fingerprint: string
  report: DatasetReport
}
export interface DatasetVersion extends DatasetPreview {
  id: string
  project_id: string
  name: string
  description: string
  base_version_id: string | null
  created_at: string
  options: DatasetOptions
}
export interface DatasetImage extends DataImage {
  split: 'train' | 'val' | 'test'
  state: 'completed' | 'empty'
  revision: number
  objects: Box[]
}
export const splitLabels = { train: '训练集', val: '验证集', test: '测试集' }
