import { request } from '../../lib/http'

export interface Project {
  access_role?: import('../accounts/session').ProjectRole | null
  id: string
  name: string
  description: string
  task: 'detect'
  archived: boolean
  created_at: string
  updated_at: string
  cover_image_id?: string | null
  image_count: number
  category_count: number
}
export interface ProjectInput {
  name: string
  description: string
  task: 'detect'
}
export interface Category {
  id: string
  project_id: string
  name: string
  description: string
  color: string
  created_at: string
}
export const categoryLabel = (category: Pick<Category, 'name' | 'description'>) =>
  category.description ? `${category.name} · ${category.description}` : category.name
export interface Page<T> {
  items: T[]
  total: number
  page: number
  page_size: number
}
export interface DataImage {
  id: string
  project_id: string
  batch_id: string
  filename: string
  width: number
  height: number
  size_bytes: number
  created_at: string
  source_video?: string | null
  timestamp_seconds?: number | null
  annotation_state?: import('../annotations/api').AnnotationState
  annotation_revision?: number
}
export interface ImportBatch {
  id: string
  project_id: string
  name: string
  state: 'uploading' | 'queued' | 'running' | 'completed' | 'cancelled' | 'failed'
  video?: {
    filename: string
    sha256: string
    interval_seconds: number
    start_seconds: number
    end_seconds: number | null
    duration_seconds: number | null
    position_seconds: number
    extracted: number
    status: 'pending' | 'completed' | 'failed'
    error: string
  } | null
  total: number
  succeeded: number
  duplicate: number
  failed: number
  pending: number
  created_at: string
}
export interface ImportIssue {
  id: string
  filename: string
  state: 'failed' | 'duplicate'
  error: string
}
export const projectPath = (id: string) => `/projects/${encodeURIComponent(id)}`
export const getProject = (id: string) => request<Project>(projectPath(id))
export const imageUrl = (project: string, id: string, variant: 'original' | 'thumbnail') =>
  `/api${projectPath(project)}/images/${encodeURIComponent(id)}/${variant}`
export const dateLabel = (value: string) => new Date(value).toLocaleDateString('zh-CN')
