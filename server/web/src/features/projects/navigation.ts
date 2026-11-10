import { readonly, shallowRef } from 'vue'
import type { Project } from './api'

// Session-only navigation history. Entries come from successfully loaded projects.
const recent = shallowRef<Project[]>([])
export const recentProjects = readonly(recent)
export function rememberProject(project: Project) {
  recent.value = [project, ...recent.value.filter((item) => item.id !== project.id)].slice(0, 6)
}
