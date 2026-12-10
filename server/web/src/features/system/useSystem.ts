import {
  derive as computed,
  afterMount as onMounted,
  onDispose as onUnmounted,
  state as ref,
} from '../../lib/viewModel'
import { getSystem, type Role, type Service } from './api'

export function useSystem() {
  const services = ref<Service[]>([])
  const busy = ref(false)
  const error = ref('')
  const updated = ref<Date | null>(null)
  const expected = ref<Role[]>([])
  const online = computed(
    () => services.value.filter((service) => service.state === 'online').length,
  )
  let disposed = false
  let timer: ReturnType<typeof setTimeout> | undefined
  let request: AbortController | undefined

  async function refresh() {
    if (busy.value || disposed) return
    clearTimeout(timer)
    busy.value = true
    const controller = new AbortController()
    request = controller
    const timeout = setTimeout(() => controller.abort(), 4000)
    try {
      const result = await getSystem(controller.signal)
      if (disposed) return
      expected.value = result.services.map((service) => service.role)
      services.value = result.services
      updated.value = new Date()
      error.value = ''
    } catch (cause) {
      if (disposed) return
      services.value = []
      error.value =
        cause instanceof Error && cause.name !== 'AbortError'
          ? cause.message
          : '读取超时，请稍后重试。'
    } finally {
      clearTimeout(timeout)
      busy.value = false
      if (!disposed) timer = setTimeout(() => void refresh(), 5000)
    }
  }
  onMounted(() => void refresh())
  onUnmounted(() => {
    disposed = true
    clearTimeout(timer)
    request?.abort()
  })
  return { services, expected, online, busy, error, updated, refresh }
}
