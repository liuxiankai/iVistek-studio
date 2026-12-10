import { mutable as reactive } from '../../lib/viewModel'

export const assistantWindow = reactive({
  open: false,
  expanded: false,
  mounted: false,
  projectId: '',
  images: [] as string[],
  thread: '',
})

export function openAssistant(projectId?: string, images: string[] = []) {
  if (projectId !== undefined) {
    assistantWindow.projectId = projectId
    assistantWindow.images = images.slice(0, 50)
  }
  assistantWindow.mounted = true
  assistantWindow.open = true
}
