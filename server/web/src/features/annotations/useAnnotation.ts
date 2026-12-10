import { derive as computed, onDispose as onUnmounted, state as ref } from '../../lib/viewModel'
import { HttpError, message, request } from '../../lib/http'
import { platformAdmin, session } from '../accounts/session'
import {
  annotationPath,
  cloneDraft,
  type AnnotationDocument,
  type Draft,
  type SaveInput,
  type AnnotationState,
} from './api'

/** One editor owns one document. Saves are serialized and retries reuse their mutation ID. */
export function useAnnotation(projectId: string, onSaved: () => void) {
  const draft = ref<Draft>({ state: 'unannotated', objects: [] })
  const savedState = ref<AnnotationState>('unannotated')
  const imageId = ref(''),
    revision = ref(0),
    loading = ref(false),
    saving = ref(false)
  const error = ref(''),
    conflict = ref(false),
    recovery = ref(false),
    localWarning = ref('')
  const selected = ref('')
  const undoStack = ref<Draft[]>([]),
    redoStack = ref<Draft[]>([])
  const baseline = ref(JSON.stringify(draft.value))
  const dirty = computed(() => JSON.stringify(draft.value) !== baseline.value)
  let pending: SaveInput | null = null
  const uncertain = ref(false)
  let flight: Promise<boolean> | null = null
  let timer: ReturnType<typeof setTimeout> | undefined
  let disposed = false
  const key = () =>
    `ivistek:annotation:${session.value.user_id}:${session.value.workspace}:${projectId}:${imageId.value}`
  const payload = (input: Draft) => JSON.stringify(cloneDraft(input))
  function persist() {
    if (!imageId.value) return
    try {
      if (dirty.value || pending)
        localStorage.setItem(
          key(),
          JSON.stringify({ revision: revision.value, draft: draft.value, pending }),
        )
      else localStorage.removeItem(key())
      localWarning.value = ''
    } catch {
      localWarning.value = '浏览器无法保留本地草稿，请保存成功后再关闭页面。'
    }
  }
  function schedule() {
    clearTimeout(timer)
    if (!conflict.value && !recovery.value) timer = setTimeout(() => void save(), 800)
  }
  function edit(next: Draft) {
    if (loading.value || recovery.value || payload(next) === payload(draft.value)) return
    undoStack.value.push(cloneDraft(draft.value))
    if (undoStack.value.length > 100) undoStack.value.shift()
    redoStack.value = []
    draft.value = cloneDraft(next)
    persist()
    schedule()
  }
  function history(direction: 'undo' | 'redo') {
    if (recovery.value || loading.value) return
    const from = direction === 'undo' ? undoStack : redoStack
    const to = direction === 'undo' ? redoStack : undoStack
    const next = from.value.pop()
    if (!next) return
    to.value.push(cloneDraft(draft.value))
    draft.value = next
    if (!next.objects.some((box) => box.id === selected.value)) selected.value = ''
    persist()
    schedule()
  }
  async function load(id: string) {
    clearTimeout(timer)
    imageId.value = id
    loading.value = true
    error.value = ''
    conflict.value = false
    recovery.value = false
    localWarning.value = ''
    selected.value = ''
    pending = null
    uncertain.value = false
    undoStack.value = []
    redoStack.value = []
    draft.value = { state: 'unannotated', objects: [] }
    baseline.value = payload(draft.value)
    try {
      const doc = await request<AnnotationDocument>(annotationPath(projectId, id))
      if (disposed) return false
      draft.value = cloneDraft(doc)
      savedState.value = draft.value.state
      revision.value = doc.revision
      baseline.value = payload(doc)
      try {
        let raw = localStorage.getItem(key())
        if (!raw && platformAdmin.value) {
          const legacy = `ivistek:annotation:${projectId}:${id}`
          raw = localStorage.getItem(legacy)
          if (raw) {
            localStorage.setItem(key(), raw)
            localStorage.removeItem(legacy)
          }
        }
        if (raw) {
          const saved = JSON.parse(raw) as {
            revision: number
            draft: Draft
            pending: SaveInput | null
          }
          if (!saved.draft || !Array.isArray(saved.draft.objects)) throw new Error('Invalid draft')
          if (payload(saved.draft) === baseline.value) localStorage.removeItem(key())
          else {
            draft.value = cloneDraft(saved.draft)
            pending = saved.pending
            uncertain.value = !!pending
            recovery.value = true
            // A committed request whose response was lost can still be replayed safely.
            conflict.value =
              saved.revision !== doc.revision && !(pending && doc.revision === pending.revision + 1)
          }
        }
      } catch {
        localWarning.value = '本地草稿读取失败，请检查已保存标注后继续。'
      }
      return true
    } catch (cause) {
      error.value = message(cause)
      return false
    } finally {
      loading.value = false
    }
  }
  async function runSave(): Promise<boolean> {
    saving.value = true
    error.value = ''
    try {
      while ((dirty.value || pending) && !disposed) {
        pending ??= {
          ...cloneDraft(draft.value),
          task: 'detect',
          revision: revision.value,
          mutation_id: crypto.randomUUID(),
        }
        uncertain.value = true
        persist()
        const doc = await request<AnnotationDocument>(annotationPath(projectId, imageId.value), {
          method: 'PUT',
          body: JSON.stringify(pending),
        })
        revision.value = doc.revision
        savedState.value = cloneDraft(doc).state
        baseline.value = payload(doc)
        pending = null
        uncertain.value = false
        persist()
        onSaved()
      }
      return !dirty.value
    } catch (cause) {
      error.value = message(cause)
      conflict.value = cause instanceof HttpError && cause.status === 409
      if (cause instanceof HttpError && cause.status === 422) {
        pending = null
        uncertain.value = false
      }
      persist()
      return false
    } finally {
      saving.value = false
    }
  }
  async function save(): Promise<boolean> {
    clearTimeout(timer)
    if (loading.value || recovery.value || conflict.value) return false
    if (flight) return flight
    flight = runSave()
    try {
      return await flight
    } finally {
      flight = null
    }
  }
  function resume() {
    recovery.value = false
    persist()
    schedule()
  }
  function clearSaved() {
    // Only after a confirmed deletion of a flushed document; never discard an unsaved draft.
    if (dirty.value || saving.value || recovery.value || pending) return false
    clearTimeout(timer)
    imageId.value = ''
    revision.value = 0
    draft.value = { state: 'unannotated', objects: [] }
    savedState.value = 'unannotated'
    baseline.value = payload(draft.value)
    selected.value = ''
    undoStack.value = []
    redoStack.value = []
    error.value = ''
    conflict.value = false
    return true
  }
  function download() {
    const url = URL.createObjectURL(
      new Blob(
        [
          JSON.stringify(
            {
              project_id: projectId,
              image_id: imageId.value,
              revision: revision.value,
              task: 'detect',
              ...draft.value,
            },
            null,
            2,
          ),
        ],
        { type: 'application/json' },
      ),
    )
    const link = document.createElement('a')
    link.href = url
    link.download = `annotation-${imageId.value}.json`
    link.click()
    URL.revokeObjectURL(url)
  }
  async function reloadSaved() {
    if (saving.value) return
    if (dirty.value) download()
    try {
      localStorage.removeItem(key())
    } catch {
      /* load reports storage issues */
    }
    await load(imageId.value)
  }
  function beforeUnload(event: BeforeUnloadEvent) {
    if (dirty.value || saving.value || uncertain.value) {
      persist()
      event.preventDefault()
      event.returnValue = ''
    }
  }
  window.addEventListener('beforeunload', beforeUnload)
  onUnmounted(() => {
    disposed = true
    clearTimeout(timer)
    window.removeEventListener('beforeunload', beforeUnload)
  })
  return {
    draft,
    savedState,
    imageId,
    revision,
    loading,
    saving,
    error,
    conflict,
    recovery,
    localWarning,
    dirty,
    uncertain,
    selected,
    undoStack,
    redoStack,
    edit,
    history,
    clearSaved,
    load,
    save,
    resume,
    download,
    reloadSaved,
  }
}
