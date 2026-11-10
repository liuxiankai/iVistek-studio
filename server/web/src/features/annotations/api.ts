import { projectPath } from '../projects/api'

export type AnnotationState = 'unannotated' | 'completed' | 'empty'
export interface Box {
  id: string
  category_id: string
  kind: 'bbox'
  x: number
  y: number
  width: number
  height: number
}
export interface Draft {
  state: AnnotationState
  objects: Box[]
}
export interface AnnotationDocument extends Draft {
  task: 'detect'
  revision: number
  updated_at: string | null
}
export interface SaveInput extends Draft {
  task: 'detect'
  revision: number
  mutation_id: string
}
export interface Quality {
  total: number
  states: Record<AnnotationState, number>
  tiny_images: number
  categories: {
    id: string
    name: string
    description: string
    color: string
    images: number
    objects: number
  }[]
}
export const stateLabels: Record<AnnotationState, string> = {
  unannotated: '未标注',
  completed: '已标注',
  empty: '无目标',
}
export const annotationPath = (projectId: string, imageId: string) =>
  `${projectPath(projectId)}/images/${encodeURIComponent(imageId)}/annotation`
export const cloneDraft = (draft: Draft): Draft => ({
  // Normalize browser drafts written by older versions as well as current edits.
  state: draft.objects.length ? 'completed' : draft.state === 'empty' ? 'empty' : 'unannotated',
  objects: draft.objects.map((box) => ({
    id: box.id.replaceAll('-', ''),
    category_id: box.category_id.replaceAll('-', ''),
    kind: 'bbox',
    x: box.x,
    y: box.y,
    width: box.width,
    height: box.height,
  })),
})
