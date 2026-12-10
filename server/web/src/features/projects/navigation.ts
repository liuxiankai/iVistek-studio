import { identity as readonly, shallowState as shallowRef } from '../../lib/viewModel'
import type { Project } from './api'

// Session-only navigation history. Entries come from successfully loaded projects.
const recent = shallowRef<Project[]>([])
export const recentProjects = readonly(recent)
export function forgetProject(projectId: string) {
  recent.value = recent.value.filter((item) => item.id !== projectId)
}
export function rememberProject(project: Project) {
  recent.value = [project, ...recent.value.filter((item) => item.id !== project.id)].slice(0, 6)
}
