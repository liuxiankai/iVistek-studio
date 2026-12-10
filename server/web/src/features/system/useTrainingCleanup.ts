import { derive as computed, state as ref } from '../../lib/viewModel'
import { HttpError, message, request } from '../../lib/http'

export interface StorageTask {
  id: string
  name: string
  state: string
  project_id?: string
  project_name?: string
  dataset_id?: string
  dataset_name?: string
}
export interface StorageResource {
  source: 'platform' | 'trainer'
  kind: string
  key: string
  bytes: number | null
  complete: boolean
  cleanable: boolean
  reason: string
  fingerprint: string
  tasks: StorageTask[]
}
export interface StorageOverview {
  items: StorageResource[]
  tasks?: StorageTask[]
  total: number
  page_size: number
  trainer_state: string
}
export const resourceNames: Record<string, string> = {
  package: '平台数据包缓存',
  blob: '训练端共用数据包',
  dataset: '任务解压图片',
  outputs: '模型权重与训练结果',
  records: '任务参数与日志',
}
export const identity = (item: StorageResource) => `${item.source}:${item.kind}:${item.key}`
export function canClean(item: StorageResource) {
  return (
    item.cleanable &&
    item.complete &&
    item.bytes !== null &&
    Number.isSafeInteger(item.bytes) &&
    item.bytes > 0 &&
    /^[a-f0-9]{64}$/.test(item.fingerprint) &&
    ((item.source === 'platform' && item.kind === 'package') ||
      (item.source === 'trainer' && ['dataset', 'blob'].includes(item.kind)))
  )
}
export function bytes(value: number | null) {
  if (value === null) return '未知'
  if (value < 1024) return `${value} B`
  if (value < 1024 ** 2) return `${(value / 1024).toFixed(2)} KiB`
  if (value < 1024 ** 3) return `${(value / 1024 ** 2).toFixed(2)} MiB`
  return `${(value / 1024 ** 3).toFixed(2)} GiB`
}
interface Payload {
  request_id: string
  source: 'platform' | 'trainer'
  kind: string
  key: string
  fingerprint: string
}
interface Result {
  state: string
  released_bytes: number
  reason: string
}
interface Operation {
  payload: Payload
  label: string
  estimate: number
  state: 'pending' | 'running' | 'unknown' | 'settled'
  result?: Result
  error: string
}
interface Batch {
  operations: Operation[]
  skipped: { label: string; reason: string }[]
  selected: number
  started: boolean
}
const storageKey = 'ivistek.training-cleanup.v1'
const resultStates = ['completed', 'partial', 'blocked', 'changed', 'interrupted']
function object(value: unknown): value is Record<string, unknown> {
  return !!value && typeof value === 'object' && !Array.isArray(value)
}
function validResult(value: unknown): value is Result {
  return (
    object(value) &&
    typeof value.state === 'string' &&
    resultStates.includes(value.state) &&
    typeof value.released_bytes === 'number' &&
    Number.isSafeInteger(value.released_bytes) &&
    value.released_bytes >= 0 &&
    typeof value.reason === 'string'
  )
}
function restore(): Batch | undefined {
  try {
    const value: unknown = JSON.parse(sessionStorage.getItem(storageKey) ?? 'null')
    if (
      !object(value) ||
      !Array.isArray(value.operations) ||
      !value.operations.length ||
      value.operations.length > 100 ||
      typeof value.selected !== 'number' ||
      !Number.isSafeInteger(value.selected) ||
      value.selected < value.operations.length ||
      typeof value.started !== 'boolean' ||
      !Array.isArray(value.skipped)
    )
      return
    const operations: Operation[] = []
    const seen = new Set<string>()
    for (const op of value.operations) {
      if (!object(op) || !object(op.payload)) return
      const p = op.payload
      if (
        typeof p.request_id !== 'string' ||
        !/^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$/.test(p.request_id) ||
        !(
          (p.source === 'platform' && p.kind === 'package') ||
          (p.source === 'trainer' && (p.kind === 'dataset' || p.kind === 'blob'))
        ) ||
        typeof p.key !== 'string' ||
        !/^(?:[a-f0-9]{32}|[a-f0-9]{64})$/.test(p.key) ||
        typeof p.fingerprint !== 'string' ||
        !/^[a-f0-9]{64}$/.test(p.fingerprint)
      )
        return
      if (
        typeof op.label !== 'string' ||
        typeof op.estimate !== 'number' ||
        !Number.isSafeInteger(op.estimate) ||
        op.estimate < 0 ||
        !['pending', 'running', 'unknown', 'settled'].includes(String(op.state)) ||
        typeof op.error !== 'string'
      )
        return
      if (op.state === 'settled' && !validResult(op.result)) return
      const key = `${p.source}:${p.kind}:${p.key}`
      if (seen.has(key)) return
      seen.add(key)
      operations.push({
        payload: {
          request_id: p.request_id,
          source: p.source,
          kind: p.kind,
          key: p.key,
          fingerprint: p.fingerprint,
        },
        label: op.label,
        estimate: op.estimate,
        state: op.state === 'settled' ? 'settled' : op.state === 'pending' ? 'pending' : 'unknown',
        result: op.state === 'settled' ? (op.result as Result) : undefined,
        error: op.error,
      })
    }
    if (
      !value.skipped.every(
        (item) => object(item) && typeof item.label === 'string' && typeof item.reason === 'string',
      )
    )
      return
    return {
      operations,
      skipped: value.skipped as Batch['skipped'],
      selected: value.selected,
      started: value.started,
    }
  } catch {
    return
  }
}

export function useTrainingCleanup(refresh: () => Promise<StorageOverview | undefined>) {
  const batch = ref<Batch | undefined>(restore())
  const open = ref(false),
    checking = ref(false),
    running = ref(false),
    stopRequested = ref(false)
  const error = ref(''),
    persistenceError = ref('')
  const candidates = ref<StorageResource[]>([])
  const outstanding = computed(
    () => batch.value?.operations.filter((op) => op.state !== 'settled') ?? [],
  )
  const unresolved = computed(() => !!batch.value?.started && outstanding.value.length > 0)
  const released = computed(
    () =>
      batch.value?.operations.reduce((sum, op) => sum + (op.result?.released_bytes ?? 0), 0) ?? 0,
  )
  const estimate = computed(
    () => batch.value?.operations.reduce((sum, op) => sum + op.estimate, 0) ?? 0,
  )
  const settled = computed(
    () => batch.value?.operations.filter((op) => op.state === 'settled').length ?? 0,
  )
  const summary = computed(
    () =>
      `已确认 ${settled.value}/${batch.value?.operations.length ?? 0} 项，累计确认释放 ${bytes(released.value)}`,
  )
  function persist() {
    try {
      if (batch.value) sessionStorage.setItem(storageKey, JSON.stringify(batch.value))
      else sessionStorage.removeItem(storageKey)
      persistenceError.value = ''
    } catch {
      persistenceError.value = '浏览器无法保存本次进度，请保持页面打开直至处理完成。'
    }
  }
  async function check() {
    if (checking.value || running.value || unresolved.value) return
    checking.value = true
    error.value = ''
    batch.value = undefined
    persist()
    try {
      const fresh = await refresh()
      if (!fresh) throw new Error('无法重新核对缓存，请刷新后重试')
      const lookup = new Map(fresh.items.map((item) => [identity(item), item]))
      const next: Batch = {
        operations: [],
        skipped: [],
        selected: candidates.value.length,
        started: false,
      }
      for (const item of candidates.value) {
        const current = lookup.get(identity(item))
        const label = `${resourceNames[item.kind] ?? '缓存'} · ${item.tasks[0]?.name ?? '关联训练任务'}`
        if (!current || !canClean(current)) {
          next.skipped.push({
            label,
            reason: current?.reason ?? '任务列表已变化，本次不清理；请刷新后重新选择',
          })
          continue
        }
        next.operations.push({
          payload: {
            request_id: crypto.randomUUID(),
            source: current.source,
            kind: current.kind,
            key: current.key,
            fingerprint: current.fingerprint,
          },
          label,
          estimate: current.bytes ?? 0,
          state: 'pending',
          error: '',
        })
      }
      batch.value = next
      persist()
    } catch (cause) {
      error.value = message(cause)
    } finally {
      checking.value = false
    }
  }
  async function choose(items: StorageResource[]) {
    if (checking.value || running.value || !items.length) return
    open.value = true
    if (unresolved.value) return
    candidates.value = [...new Map(items.map((item) => [identity(item), item])).values()]
    await check()
  }
  async function run() {
    if (!batch.value || running.value || checking.value || !outstanding.value.length) return
    running.value = true
    stopRequested.value = false
    error.value = ''
    batch.value.started = true
    try {
      for (const op of batch.value.operations) {
        if (stopRequested.value) break
        if (op.state === 'settled') continue
        op.state = 'running'
        op.error = ''
        persist()
        try {
          const result = await request<Result>('/storage/training/clean', {
            method: 'POST',
            timeoutMs: 35000,
            body: JSON.stringify(op.payload),
          })
          if (!validResult(result)) throw new Error('清理结果不完整，请重试确认')
          op.result = result
          op.state = 'settled'
        } catch (cause) {
          if (cause instanceof HttpError && [404, 409, 422].includes(cause.status)) {
            op.result = { state: 'blocked', released_bytes: 0, reason: message(cause) }
            op.state = 'settled'
          } else {
            op.state = 'unknown'
            op.error = message(cause)
            error.value = `${message(cause)}。已暂停后续清理，重试沿用原请求，仅处理未确认项。`
          }
        }
        persist()
        if (op.state === 'unknown') break
      }
    } finally {
      running.value = false
      persist()
    }
  }
  async function close() {
    if (checking.value || running.value) return
    open.value = false
    if (!batch.value?.started) {
      batch.value = undefined
      persist()
    } else await refresh()
  }
  return {
    batch,
    open,
    checking,
    running,
    stopRequested,
    error,
    persistenceError,
    outstanding,
    unresolved,
    released,
    estimate,
    settled,
    summary,
    choose,
    check,
    run,
    close,
  }
}
