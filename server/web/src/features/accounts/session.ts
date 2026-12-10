import { derive as computed, state as ref } from '../../lib/viewModel'
import { request, setRequestWorkspace } from '../../lib/http'

export type SpaceRole = 'owner' | 'admin' | 'member'
export type ProjectRole = 'lead' | 'engineer' | 'annotator' | 'viewer'
export function managesProject(project?: { access_role?: ProjectRole | null }) {
  return manager.value || project?.access_role === 'lead'
}
export function runsModels(project?: { access_role?: ProjectRole | null }) {
  return managesProject(project) || project?.access_role === 'engineer'
}
export const roles = {
  owner: '所有者',
  admin: '管理员',
  member: '普通成员',
  lead: '项目负责人',
  engineer: '算法成员',
  annotator: '标注成员',
  viewer: '只读成员',
}
interface Session {
  setup_required?: boolean
  can_setup?: boolean
  manages_platform?: boolean
  can_use_inspection?: boolean
  user: string | null
  user_id?: string
  workspace?: string
  spaces?: { id: string; name: string; role: SpaceRole }[]
}
export const session = ref<Session>({ user: null })
export const space = computed(() =>
  session.value.spaces?.find((s) => s.id === session.value.workspace),
)
export const manager = computed(
  () => space.value?.role === 'owner' || space.value?.role === 'admin',
)
export const platformAdmin = computed(() => session.value.manages_platform === true)
export const canUseInspection = computed(
  () => manager.value || session.value.can_use_inspection === true,
)
export const sessionError = ref('')
export async function refreshSession() {
  try {
    session.value = await request<Session>('/account/session')
    setRequestWorkspace(session.value.workspace ?? '')
    sessionError.value = ''
  } catch {
    sessionError.value = '无法读取登录状态，请检查服务连接后重试。'
  }
}
export async function switchSpace(id: string) {
  await request('/account/spaces/' + id + '/select', { method: 'POST' })
  location.replace('/projects')
}
