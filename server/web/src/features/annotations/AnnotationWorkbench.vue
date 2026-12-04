<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate, useRoute, useRouter } from 'vue-router'
import { NAlert, NButton, NInput, NSelect, NTag, useMessage } from 'naive-ui'
import {
  ArrowLeft,
  ChevronLeft,
  ChevronRight,
  PanelLeftClose,
  PanelLeftOpen,
  Undo2,
  Redo2,
  Save,
  Trash2,
  Download,
  Plus,
  Pencil,
  ScanSearch,
  Search,
  SquareDashedMousePointer,
  Film,
  Copy,
  Image as ImageIcon,
} from '@lucide/vue'
import { message, request } from '../../lib/http'
import { platformAdmin, managesProject, runsModels } from '../accounts/session'
import AppDialog from '../../components/AppDialog.vue'
import PagePagination from '../../components/PagePagination.vue'
import {
  getProject,
  imageUrl,
  projectPath,
  categoryLabel,
  type Category,
  type DataImage,
  type Page,
  type Project,
} from '../projects/api'
import { rememberProject } from '../projects/navigation'
import CategoryEditor from '../projects/CategoryEditor.vue'
import CategoryDeleteDialog from '../projects/CategoryDeleteDialog.vue'
import AnnotationCanvas from './AnnotationCanvas.vue'
import AssistanceDialog from './AssistanceDialog.vue'
import AIJobsDialog from '../ai/AIJobsDialog.vue'
import { stateLabels, type AnnotationState, type Box, type Quality } from './api'
import { useAnnotation } from './useAnnotation'
import AnnotationReview from '../validation/AnnotationReview.vue'
import { reviewLabels, type ReviewImage } from '../validation/api'

const route = useRoute(),
  router = useRouter()
const projectId = String(route.params.projectId)
const notices = useMessage()
const deletingImage = ref<WorkbenchImage | null>(null),
  deletingBusy = ref(false),
  deleteError = ref('')
const reviewRun = typeof route.query.review === 'string' ? route.query.review : ''
const newIssuesBaseline =
  typeof route.query.new_issues_baseline === 'string' ? route.query.new_issues_baseline : undefined
type WorkbenchImage = DataImage & { review?: ReviewImage['review'] }
const clearDialog = ref(false),
  clearBusy = ref(false)
const reviewBusy = ref(false)
const aiAssisting = ref(false)
const aiUpdated = ref(false)
const assisting = ref(false),
  assistanceModel = ref('')
const project = ref<Project>(),
  categories = ref<Category[]>([]),
  images = ref<WorkbenchImage[]>([])
const current = ref<WorkbenchImage | null>(null),
  category = ref(''),
  search = ref(''),
  filter = ref(
    ['unannotated', 'completed', 'empty'].includes(String(route.query.state))
      ? String(route.query.state)
      : '',
  )
const filesCollapsed = ref(false)
const imageList = ref<HTMLDivElement>()
watch(
  [() => current.value?.id, images, imageList, filesCollapsed],
  () => {
    const list = imageList.value
    const active = list?.querySelector<HTMLElement>('.annotation-file[aria-current="true"]')
    if (!list || !active) return
    // Scroll only the sidebar, without moving the canvas or taking keyboard focus.
    const viewport = list.getBoundingClientRect()
    const item = active.getBoundingClientRect()
    const top = viewport.top + list.clientTop
    const bottom = top + list.clientHeight
    if (item.top < top) list.scrollTop += item.top - top
    else if (item.bottom > bottom) list.scrollTop += item.bottom - bottom
  },
  { flush: 'post' },
)
// A snapshot of the last successfully saved image we left, not a live reference.
const previousAnnotation = ref<{ imageId: string; filename: string; objects: Box[] } | null>(null)
const inheriting = ref(false)
const qualityFilter = ref(route.query.quality === 'tiny' ? 'tiny' : '')
const deletedImageIds = new Set<string>()
const pageSize = ref(48)
const page = ref(1),
  total = ref(0),
  busy = ref(true),
  failure = ref(''),
  interaction = ref(false)
const quality = ref<Quality>()
const categoryEditor = ref<Category | null | undefined>(),
  categoryDeleting = ref<Category | null>(null),
  managingCategories = ref(false)
const session = useAnnotation(projectId, () => {
  const item = images.value.find((image) => image.id === current.value?.id)
  if (item) {
    item.annotation_state = session.savedState.value
    if (
      item.review &&
      item.review.status !== 'pending' &&
      item.review.annotation_revision !== session.revision.value
    ) {
      item.review.status = 'pending'
      item.review.stale = true
    }
  }
  void refreshQuality()
})
const {
  draft,
  savedState,
  loading,
  saving,
  error,
  conflict,
  recovery,
  localWarning,
  dirty,
  selected,
  undoStack,
  redoStack,
} = session
const readonly = computed(
  () =>
    clearDialog.value ||
    clearBusy.value ||
    !!project.value?.archived ||
    project.value?.access_role === 'viewer' ||
    busy.value ||
    loading.value ||
    recovery.value ||
    reviewBusy.value ||
    assisting.value ||
    aiAssisting.value ||
    inheriting.value ||
    !!deletingImage.value ||
    deletingBusy.value ||
    !current.value,
)
const reviewImage = computed<ReviewImage | null>(() =>
  current.value?.review ? (current.value as ReviewImage) : null,
)
async function prepareReview(complete: boolean) {
  if (
    project.value?.archived ||
    busy.value ||
    loading.value ||
    recovery.value ||
    conflict.value ||
    inheriting.value ||
    interaction.value
  )
    return null
  if (complete)
    session.edit({
      state: draft.value.objects.length ? 'completed' : 'empty',
      objects: draft.value.objects,
    })
  return (await session.save()) ? session.revision.value : null
}
function reviewUpdated(image: ReviewImage) {
  current.value = image
  const index = images.value.findIndex((item) => item.id === image.id)
  if (index >= 0) images.value[index] = image
}
const chosen = computed(() => draft.value.objects.find((box) => box.id === selected.value))
const categorySearch = ref('')
const visibleCategories = computed(() =>
  categories.value.filter((item) =>
    categoryLabel(item).toLowerCase().includes(categorySearch.value.trim().toLowerCase()),
  ),
)
const categoryCounts = computed(() => {
  const counts = new Map<string, number>()
  for (const box of draft.value.objects)
    counts.set(box.category_id, (counts.get(box.category_id) ?? 0) + 1)
  return counts
})
const states = [
  { label: '全部图片', value: '' },
  ...Object.entries(stateLabels).map(([value, label]) => ({ value, label })),
]
const pageCount = computed(() => Math.max(1, Math.ceil(total.value / pageSize.value)))
const imagePosition = computed(() => {
  const index = images.value.findIndex((image) => image.id === current.value?.id)
  return index < 0 ? null : (page.value - 1) * pageSize.value + index + 1
})
const confirmed = computed(() =>
  quality.value ? quality.value.states.completed + quality.value.states.empty : 0,
)
const progress = computed(() =>
  quality.value?.total ? Math.round((confirmed.value / quality.value.total) * 100) : 0,
)
function frameTime(seconds: number) {
  const milliseconds = Math.round(seconds * 1000)
  return `${String(Math.floor(milliseconds / 60000)).padStart(2, '0')}:${String(Math.floor(milliseconds / 1000) % 60).padStart(2, '0')}.${String(milliseconds % 1000).padStart(3, '0')}`
}
const status = computed(() =>
  recovery.value
    ? '发现本地草稿'
    : conflict.value
      ? '保存冲突'
      : error.value
        ? '保存失败'
        : saving.value
          ? '正在保存…'
          : dirty.value
            ? '待保存'
            : '已保存',
)
let disposed = false
let changing = false
function categoryName(id: string) {
  const item = categories.value.find((item) => item.id === id)
  return item ? categoryLabel(item) : '未知类别'
}
async function editCategory(item: Category | null = null) {
  if (readonly.value || interaction.value) return
  categoryEditor.value = item
}
async function deleteCategory(item: Category) {
  if (readonly.value || interaction.value || !(await flush())) return
  categoryDeleting.value = item
}
function categoriesChanged() {
  if (project.value) {
    project.value.category_count = categories.value.length
    rememberProject(project.value)
  }
  void refreshQuality()
}
function categorySaved(item: Category) {
  categorySearch.value = ''
  const index = categories.value.findIndex((current) => current.id === item.id)
  if (index < 0) {
    categories.value.push(item)
    category.value = item.id
    selected.value = ''
  } else categories.value[index] = item
  categoryEditor.value = undefined
  categoriesChanged()
}
function categoryDeleted(id: string) {
  categories.value = categories.value.filter((item) => item.id !== id)
  if (category.value === id) category.value = categories.value[0]?.id ?? ''
  // Undo must not resurrect objects referencing a class that no longer exists.
  undoStack.value = undoStack.value.filter(
    (entry) => !entry.objects.some((box) => box.category_id === id),
  )
  redoStack.value = redoStack.value.filter(
    (entry) => !entry.objects.some((box) => box.category_id === id),
  )
  categoryDeleting.value = null
  categoriesChanged()
}
async function refreshQuality() {
  try {
    const result = await request<Quality>(`${projectPath(projectId)}/quality`)
    if (!disposed) quality.value = result
  } catch {
    /* Editing remains available; quality page can retry. */
  }
}
async function flush() {
  if (clearDialog.value || clearBusy.value) return false
  if (inheriting.value) return false
  if (deletingImage.value || deletingBusy.value) return false
  if (assisting.value || aiAssisting.value) return false
  if (reviewBusy.value) return false
  if (categoryEditor.value !== undefined || categoryDeleting.value) return false
  if (interaction.value || busy.value || loading.value) return false
  if (dirty.value || saving.value || recovery.value || session.uncertain.value)
    return session.save()
  return true
}
async function open(image: WorkbenchImage, initial = false) {
  if (!initial) {
    if (changing) return
    changing = true
    if (!(await flush())) {
      changing = false
      return
    }
  }
  const previous =
    current.value && current.value.id !== image.id && session.imageId.value === current.value.id
      ? {
          imageId: current.value.id,
          filename: current.value.filename,
          objects: draft.value.objects.map((box) => ({ ...box })),
        }
      : null
  busy.value = true
  if (await session.load(image.id)) {
    current.value = image
    if (reviewRun) {
      try {
        current.value = await request<ReviewImage>(
          `${projectPath(projectId)}/reviews/${reviewRun}/${image.id}`,
        )
      } catch (cause) {
        current.value = null
        failure.value = message(cause)
      }
    }
    if (current.value && previous) previousAnnotation.value = previous
    else if (current.value?.id === previousAnnotation.value?.imageId)
      previousAnnotation.value = null
  } else {
    current.value = null
    failure.value = error.value
  }
  busy.value = false
  if (!initial) changing = false
}
async function list(
  target = 1,
  initial = false,
  preferred?: string | null,
  edge: 'first' | 'last' = 'first',
  size = pageSize.value,
) {
  if (!initial) {
    if (changing) return
    changing = true
    if (!(await flush())) {
      changing = false
      return
    }
  }
  busy.value = true
  failure.value = ''
  try {
    const query = new URLSearchParams({
      page: String(target),
      page_size: String(size),
      search: search.value,
      annotation_state: filter.value,
      quality: qualityFilter.value,
    })
    if (reviewRun) {
      query.set('run_id', reviewRun)
      query.set('status', 'all')
      if (newIssuesBaseline) query.set('new_issues_baseline', newIssuesBaseline)
      if (preferred) query.set('focus', preferred)
      else if (initial && typeof route.query.image === 'string')
        query.set('focus', route.query.image)
    }
    const result = await request<Page<WorkbenchImage>>(
      `${projectPath(projectId)}/${reviewRun ? 'reviews' : 'images'}?${query}`,
    )
    if (disposed) return
    images.value = result.items
    total.value = result.total
    page.value = result.page
    pageSize.value = size
    if (!result.items.length && target > 1) {
      await list(target - 1, true, preferred ?? null, edge)
      return
    }
    let image =
      result.items.find((item) => item.id === preferred) ??
      (edge === 'last' ? result.items.at(-1) : result.items[0])
    if (
      preferred === undefined &&
      initial &&
      typeof route.query.image === 'string' &&
      !deletedImageIds.has(route.query.image)
    )
      image = await request<WorkbenchImage>(
        `${projectPath(projectId)}/${reviewRun ? `reviews/${reviewRun}` : 'images'}/${encodeURIComponent(route.query.image)}`,
      )
    if (image) await open(image, true)
    else current.value = null
  } catch (cause) {
    failure.value = message(cause)
  } finally {
    busy.value = false
    if (!initial) changing = false
  }
}
async function confirmImageDeletion() {
  if (!managesProject(project.value)) return
  if (readonly.value || interaction.value || conflict.value || !current.value) return
  const image = current.value
  if (!(await flush()) || readonly.value || current.value?.id !== image.id) return
  deletingImage.value = image
  deleteError.value = ''
}
async function deleteCurrentImage() {
  if (!deletingImage.value || deletingBusy.value || project.value?.archived) return
  const image = deletingImage.value
  const index = images.value.findIndex((item) => item.id === image.id)
  const next = images.value[index + 1] ?? images.value[index - 1]
  deletingBusy.value = true
  deleteError.value = ''
  try {
    await request(`${projectPath(projectId)}/images/${image.id}`, { method: 'DELETE' })
  } catch (cause) {
    deleteError.value = message(cause)
    deletingBusy.value = false
    return
  }
  session.clearSaved()
  deletedImageIds.add(image.id)
  if (previousAnnotation.value?.imageId === image.id) previousAnnotation.value = null
  current.value = null
  deletingImage.value = null
  images.value = images.value.filter((item) => item.id !== image.id)
  notices.success('图片已删除')
  try {
    // Do not refocus the deleted image from an old deep-link query.
    await list(page.value, true, next?.id ?? null)
    await refreshQuality()
    const updated = await getProject(projectId)
    project.value = updated
    rememberProject(updated)
  } catch (cause) {
    failure.value = `图片已删除，刷新信息失败：${message(cause)}`
  } finally {
    deletingBusy.value = false
  }
  if (route.query.image === image.id) {
    const query = { ...route.query }
    delete query.image
    await router.replace({ query })
  }
}
async function initialize() {
  if (current.value && !(await flush())) return
  busy.value = true
  failure.value = ''
  try {
    const result = await Promise.all([
      getProject(projectId),
      request<Category[]>(`${projectPath(projectId)}/categories`),
    ])
    project.value = result[0]
    categories.value = result[1]
    category.value = result[1][0]?.id ?? ''
    rememberProject(result[0])
    await list(1, true)
    void refreshQuality()
  } catch (cause) {
    failure.value = message(cause)
  } finally {
    busy.value = false
  }
}
function change(boxes: Box[]) {
  if (readonly.value) return
  if (boxes.length > 2000) {
    failure.value = '每张图片最多 2000 个目标，请删除不需要的标注后继续。'
    return
  }
  session.edit({ state: boxes.length ? 'completed' : 'unannotated', objects: boxes })
}
function inheritPrevious() {
  if (readonly.value || interaction.value || conflict.value || changing) return
  if (categoryEditor.value !== undefined || categoryDeleting.value) return
  const source = previousAnnotation.value
  if (!source?.objects.length || source.imageId === current.value?.id) return
  if (source.objects.some((box) => !categories.value.some((item) => item.id === box.category_id))) {
    notices.warning('上一张标注包含已删除的类别，请重新打开来源图片检查。')
    return
  }
  if (draft.value.objects.length || draft.value.state === 'empty') inheriting.value = true
  else applyPrevious()
}
function applyPrevious() {
  const source = previousAnnotation.value
  inheriting.value = false
  if (readonly.value || interaction.value || conflict.value || !source?.objects.length) return
  // Normalized coordinates preserve relative positions across image sizes.
  change(source.objects.map((box) => ({ ...box, id: crypto.randomUUID().replaceAll('-', '') })))
  selected.value = ''
  notices.success(
    `已沿用「${source.filename}」的 ${source.objects.length} 个目标，请检查位置与类别。`,
  )
}
async function assist() {
  if (readonly.value || interaction.value || conflict.value || !current.value) return
  const imageId = current.value.id
  if (!(await flush())) return
  if (readonly.value || interaction.value || conflict.value || current.value?.id !== imageId) return
  assisting.value = true
}
async function openAI() {
  if (readonly.value || interaction.value || conflict.value || !current.value) return
  const id = current.value.id
  if (!(await flush()) || current.value?.id !== id) return
  aiUpdated.value = false
  aiAssisting.value = true
}
async function closeAI() {
  aiAssisting.value = false
  if (aiUpdated.value && current.value) {
    await session.load(current.value.id)
    void refreshQuality()
  }
}
async function referenceFromBox() {
  if (!chosen.value || readonly.value || !(await flush()) || !current.value) return
  const box = chosen.value
  if (!box) return
  try {
    await request(`${projectPath(projectId)}/categories/${box.category_id}/ai/from-annotation`, {
      method: 'POST',
      body: JSON.stringify({
        image_id: current.value.id,
        box_id: box.id,
        annotation_revision: session.revision.value,
      }),
    })
    notices.success('??????????????????????????')
  } catch (e) {
    notices.error(message(e))
  }
}
function adoptAssistance(boxes: Box[], modelId: string) {
  if (!assisting.value || !current.value || conflict.value || recovery.value) return
  if (draft.value.objects.length + boxes.length > 2000) return
  assistanceModel.value = modelId
  assisting.value = false
  change([...draft.value.objects, ...boxes])
}
function remove() {
  if (chosen.value) {
    change(draft.value.objects.filter((box) => box.id !== selected.value))
    selected.value = ''
  }
}
function changeCategory(value: string) {
  if (readonly.value || interaction.value || !categories.value.some((item) => item.id === value))
    return
  category.value = value
  if (chosen.value)
    change(
      draft.value.objects.map((box) =>
        box.id === selected.value ? { ...box, category_id: value } : box,
      ),
    )
}
async function clearCurrent() {
  if (
    clearBusy.value ||
    project.value?.archived ||
    !current.value ||
    conflict.value ||
    recovery.value
  )
    return
  clearBusy.value = true
  try {
    session.edit({ state: 'unannotated', objects: [] })
    selected.value = ''
    if (await session.save()) {
      clearDialog.value = false
      notices.success('已清空标注，可通过撤销恢复')
    }
  } finally {
    clearBusy.value = false
  }
}
async function finish(state: AnnotationState) {
  if (readonly.value || interaction.value) return
  if ((state === 'empty' || state === 'unannotated') && draft.value.objects.length) return
  session.edit({ state, objects: draft.value.objects })
  await session.save()
}
async function nextPendingReview() {
  if (!reviewRun || !current.value || busy.value) return
  const index = images.value.findIndex((image) => image.id === current.value?.id)
  const next = images.value.slice(index + 1).find((image) => image.review?.status === 'pending')
  if (next) {
    await open(next)
    return
  }
  const origin = current.value.id
  busy.value = true
  let target: WorkbenchImage | undefined
  try {
    const query = new URLSearchParams({
      run_id: reviewRun,
      status: 'pending',
      page: '1',
      page_size: '1',
      search: search.value,
    })
    if (newIssuesBaseline) query.set('new_issues_baseline', newIssuesBaseline)
    const remaining = await request<Page<WorkbenchImage>>(
      `${projectPath(projectId)}/reviews?${query}`,
    )
    target = remaining.items[0]
    if (!target && !disposed) notices.success('当前范围内的待复核图片已处理完')
  } catch (cause) {
    if (!disposed) failure.value = message(cause)
  } finally {
    busy.value = false
  }
  if (!disposed && current.value?.id === origin && target) await list(1, false, target.id)
}
async function adjacent(direction: -1 | 1) {
  if (busy.value || interaction.value) return
  const index = images.value.findIndex((image) => image.id === current.value?.id)
  const next = images.value[index + direction]
  if (next) await open(next)
  else if (direction === 1 && page.value < pageCount.value) await list(page.value + 1)
  else if (direction === -1 && page.value > 1) {
    await list(page.value - 1, false, null, 'last')
  }
}
function key(event: KeyboardEvent) {
  if (event.isComposing) return
  if (inheriting.value) return
  if (deletingImage.value || deletingBusy.value) return
  if (assisting.value || aiAssisting.value) return
  if (reviewBusy.value) return
  if (categoryEditor.value !== undefined || categoryDeleting.value) return
  if (
    (event.target as HTMLElement)?.closest(
      'input,textarea,select,[contenteditable="true"],[role="dialog"],[role="combobox"]',
    ) ||
    interaction.value ||
    busy.value ||
    !current.value
  )
    return
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's') {
    event.preventDefault()
    void session.save()
    return
  }
  if (event.ctrlKey || event.metaKey) {
    if (!readonly.value && event.key.toLowerCase() === 'z') {
      event.preventDefault()
      session.history(event.shiftKey ? 'redo' : 'undo')
    }
    if (!readonly.value && event.key.toLowerCase() === 'y') {
      event.preventDefault()
      session.history('redo')
    }
    return
  }
  if (event.altKey) return
  if (event.key.toLowerCase() === 'a') {
    event.preventDefault()
    void adjacent(-1)
  }
  if (event.key.toLowerCase() === 'd') {
    event.preventDefault()
    void adjacent(1)
  }
  if (readonly.value) return
  if (!event.shiftKey && event.key.toLowerCase() === 'r') {
    event.preventDefault()
    if (!event.repeat) inheritPrevious()
    return
  }
  if (event.shiftKey && event.key === 'Delete') {
    event.preventDefault()
    if (!event.repeat) void confirmImageDeletion()
    return
  }
  if (!event.shiftKey && event.key.toLowerCase() === 'n') {
    event.preventDefault()
    if (!event.repeat) void finish('empty')
    return
  }
  if (event.key === 'Delete' || event.key === 'Backspace') {
    event.preventDefault()
    remove()
  }
  if (/^[1-9]$/.test(event.key)) {
    const item = categories.value[Number(event.key) - 1]
    if (item) changeCategory(item.id)
  }
}
const reviewOrigin =
  typeof window.history.state?.back === 'string'
    ? router.resolve(window.history.state.back)
    : undefined
const fromValidation = reviewOrigin?.path === `/projects/${projectId}/validation`
const returnLabel = reviewRun
  ? fromValidation && reviewOrigin?.query.view !== 'reviews'
    ? '返回验证结果'
    : '返回问题复核'
  : '返回图片数据'
function returnToList() {
  if (!reviewRun) {
    void router.push(`/projects/${projectId}/images`)
    return
  }
  const path = `/projects/${projectId}/validation`
  if (fromValidation) router.back()
  else
    void router.push({
      path,
      query: { view: 'reviews', run: reviewRun, new_issues_baseline: newIssuesBaseline },
    })
}
onBeforeRouteLeave(flush)
onBeforeRouteUpdate(flush)
onMounted(() => {
  void initialize()
  window.addEventListener('keydown', key)
})
onUnmounted(() => {
  disposed = true
  window.removeEventListener('keydown', key)
})
</script>
<template>
  <div class="annotation-workbench">
    <header class="annotation-header">
      <NButton
        quaternary
        :aria-label="returnLabel"
        :title="returnLabel"
        :disabled="busy || interaction || reviewBusy"
        @click="returnToList"
        ><ArrowLeft :size="18"
      /></NButton>
      <div class="annotation-heading">
        <h1>
          <strong :title="project?.name">{{ project?.name || '标注工作台' }}</strong
          ><small>标注工作台</small>
        </h1>
        <span :title="current?.filename">{{ current?.filename || '目标检测标注' }}</span>
      </div>
      <NTag v-if="project?.archived" size="small">已归档 · 只读</NTag>
      <span
        class="save-status"
        :class="{ 'has-warning': error || conflict || recovery, 'is-pending': saving || dirty }"
        role="status"
        >{{ current ? status : '' }}</span
      >
      <div class="annotation-history">
        <NButton
          :disabled="readonly || interaction || !undoStack.length"
          title="撤销 Ctrl+Z"
          aria-label="撤销标注"
          @click="session.history('undo')"
          ><Undo2 :size="16"
        /></NButton>
        <NButton
          :disabled="readonly || interaction || !redoStack.length"
          title="重做 Ctrl+Shift+Z"
          aria-label="重做标注"
          @click="session.history('redo')"
          ><Redo2 :size="16"
        /></NButton>
      </div>
      <NButton
        :disabled="readonly || interaction || !current || conflict"
        :loading="saving"
        @click="session.save"
        ><Save :size="15" />保存</NButton
      >
      <NButton
        v-if="platformAdmin"
        :disabled="readonly || interaction || !current || conflict"
        @click="assist"
        ><ScanSearch :size="15" />辅助标注</NButton
      >
      <NButton
        :disabled="readonly || interaction || conflict || !previousAnnotation?.objects.length"
        aria-label="沿用上一张标注"
        aria-keyshortcuts="R"
        :title="
          previousAnnotation
            ? `沿用刚才离开的图片：${previousAnnotation.filename}（R）`
            : '先标注一张图片，再切换到另一张使用（R）'
        "
        @click="inheritPrevious"
        ><Copy :size="15" />沿用上一张 <kbd>R</kbd></NButton
      >
      <NButton
        v-if="platformAdmin"
        :disabled="readonly || interaction || !current || conflict"
        @click="openAI"
        >AI 样例标注</NButton
      >
      <NButton
        v-if="platformAdmin"
        :disabled="readonly || interaction || !chosen || conflict"
        @click="referenceFromBox"
        >选中框设为样例</NButton
      >
    </header>
    <AIJobsDialog
      v-if="aiAssisting && current"
      :project-id="projectId"
      :image-ids="[current.id]"
      current-only
      @close="closeAI"
      @saved="aiUpdated = true"
    />
    <AssistanceDialog
      v-if="assisting && current"
      :project-id="projectId"
      :image="current"
      :categories="categories"
      :revision="session.revision.value"
      :existing="draft.objects"
      :model-id="assistanceModel"
      @close="assisting = false"
      @adopt="adoptAssistance"
    />
    <AnnotationReview
      v-if="reviewImage"
      :project-id="projectId"
      :image="reviewImage"
      :revision="session.revision.value"
      :readonly="readonly || interaction || !runsModels(project)"
      :prepare="prepareReview"
      :source-category="
        typeof route.query.sourceCategory === 'string' ? route.query.sourceCategory : undefined
      "
      :empty-draft="!draft.objects.length"
      @next="nextPendingReview"
      @busy="reviewBusy = $event"
      @updated="reviewUpdated"
      @reload="initialize"
    />
    <NAlert v-if="failure" type="error" :show-icon="false" class="feedback" role="alert"
      >{{ failure }}<NButton :disabled="busy" @click="initialize">重新加载</NButton></NAlert
    >
    <NAlert
      v-if="error || recovery || localWarning"
      :type="error ? 'error' : 'warning'"
      :show-icon="false"
      class="feedback"
      role="alert"
    >
      {{
        error ||
        (recovery ? '发现上次未保存的本地草稿。请选择恢复，或导出后载入服务端版本。' : localWarning)
      }}
      <NButton
        v-if="recovery && !conflict && !project?.archived && project?.access_role !== 'viewer'"
        @click="session.resume"
        >恢复草稿</NButton
      >
      <NButton v-if="error && !conflict" :disabled="saving || recovery" @click="session.save"
        >重试保存</NButton
      >
      <NButton v-if="conflict || recovery" @click="session.download"
        ><Download :size="14" />导出草稿</NButton
      >
      <NButton v-if="conflict || recovery" :disabled="saving" @click="session.reloadSaved"
        >导出草稿并载入已保存版本</NButton
      >
    </NAlert>
    <div class="annotation-columns" :class="{ 'files-collapsed': filesCollapsed }">
      <aside class="annotation-files">
        <div class="annotation-side-title">
          <h2>
            {{
              newIssuesBaseline && reviewRun
                ? '新增问题图片'
                : reviewRun
                  ? '本次复核图片'
                  : '图片列表'
            }}
          </h2>
          <span class="annotation-count">{{ total.toLocaleString() }} 张</span>
          <NButton
            quaternary
            circle
            size="small"
            :aria-label="filesCollapsed ? '展开图片列表' : '收起图片列表'"
            :title="filesCollapsed ? '展开图片列表' : '收起图片列表'"
            :aria-expanded="!filesCollapsed"
            @click="filesCollapsed = !filesCollapsed"
            ><component :is="filesCollapsed ? PanelLeftOpen : PanelLeftClose" :size="16"
          /></NButton>
        </div>
        <form @submit.prevent="list()">
          <NInput
            v-model:value="search"
            placeholder="搜索文件名"
            :input-props="{ 'aria-label': '搜索待标注图片' }"
            :disabled="busy || interaction"
            ><template #prefix><Search :size="15" /></template
          ></NInput>
        </form>
        <NSelect
          v-if="!reviewRun"
          :value="filter"
          :options="states"
          :disabled="busy || interaction"
          aria-label="标注状态筛选"
          @update:value="
            async (value: string) => {
              if (await flush()) {
                filter = value
                await list()
              }
            }
          "
        />
        <NButton
          v-if="qualityFilter"
          size="small"
          :disabled="busy"
          @click="
            async () => {
              if (await flush()) {
                qualityFilter = ''
                await list()
              }
            }
          "
          >异常小框筛选 · 清除</NButton
        >
        <div ref="imageList" class="annotation-file-list">
          <button
            v-for="(image, index) in images"
            :key="image.id"
            class="annotation-file"
            :class="{ active: current?.id === image.id }"
            :disabled="busy || interaction"
            :aria-label="`标注图片 ${image.filename}`"
            :aria-current="current?.id === image.id ? 'true' : undefined"
            :title="image.filename"
            @click="open(image)"
          >
            <img :src="imageUrl(projectId, image.id, 'thumbnail')" alt="" loading="lazy" /><span
              ><strong>{{
                image.timestamp_seconds != null
                  ? frameTime(image.timestamp_seconds)
                  : image.filename
              }}</strong>
              <span v-if="image.timestamp_seconds != null" class="annotation-file-name">{{
                image.filename
              }}</span>
              <small
                ><span
                  class="annotation-state-dot"
                  :data-state="image.annotation_state || 'unannotated'"
                />{{
                  image.review
                    ? reviewLabels[image.review.status]
                    : stateLabels[image.annotation_state || 'unannotated']
                }}<span class="annotation-file-index">{{
                  String((page - 1) * pageSize + index + 1).padStart(3, '0')
                }}</span></small
              ></span
            >
          </button>
          <p v-if="!busy && !images.length" class="muted">没有匹配的图片。</p>
        </div>
        <PagePagination
          class="annotation-pagination"
          :page="page"
          :page-size="pageSize"
          :total="total"
          :busy="busy || interaction"
          @change="list($event)"
          @size-change="list(1, false, null, 'first', $event)"
        />
      </aside>
      <section class="annotation-center">
        <AnnotationCanvas
          v-if="current"
          :key="current.id"
          :src="imageUrl(projectId, current.id, 'original')"
          :width="current.width"
          :height="current.height"
          :boxes="draft.objects"
          :categories="categories"
          :category="category"
          :selected="selected"
          :readonly="readonly"
          @change="change"
          @select="selected = $event"
          @interaction="interaction = $event"
          @category="changeCategory"
        />
        <div v-else class="empty-state">
          <h2>{{ busy ? '正在加载…' : '选择图片开始标注' }}</h2>
          <p>先导入图片并配置类别，再在这里绘制目标框。</p>
        </div>
        <div class="annotation-image-nav">
          <NButton :disabled="busy || interaction || !current" @click="adjacent(-1)"
            ><ChevronLeft :size="15" />上一张 <kbd>A</kbd></NButton
          ><span v-if="current" class="annotation-position"
            ><span v-if="imagePosition">{{ imagePosition }} / {{ total }}</span
            ><span class="annotation-state-badge" :data-state="savedState">{{
              stateLabels[savedState]
            }}</span
            ><span>{{ draft.objects.length }} 个目标</span></span
          ><NButton :disabled="busy || interaction || !current" @click="adjacent(1)"
            >下一张 <kbd>D</kbd><ChevronRight :size="15"
          /></NButton>
        </div>
      </section>
      <aside class="annotation-inspector">
        <section class="annotation-inspector-section">
          <div class="annotation-side-title">
            <h2>{{ chosen ? '目标类别' : '绘制类别' }}</h2>
            <span>快捷键 1–9</span>
          </div>
          <p v-if="chosen" class="annotation-category-hint">
            点击类别可修改选中目标；未选中目标时设置绘制类别。
          </p>
          <NInput
            v-if="categories.length > 8 || categorySearch"
            v-model:value="categorySearch"
            size="small"
            placeholder="搜索类别"
            :input-props="{ 'aria-label': '搜索标注类别' }"
          />
          <div
            v-if="categories.length"
            class="annotation-visible-categories"
            role="group"
            aria-label="当前标注类别"
          >
            <div
              v-for="item in visibleCategories"
              :key="item.id"
              class="annotation-class-row"
              :class="{ active: (chosen?.category_id || category) === item.id }"
            >
              <button
                class="annotation-class-choice"
                :aria-label="`选择类别 ${categoryLabel(item)}`"
                :aria-pressed="(chosen?.category_id || category) === item.id"
                :disabled="readonly || interaction"
                :title="categoryLabel(item)"
                @click="changeCategory(item.id)"
              >
                <span class="color-dot" :style="{ background: item.color }" />
                <span class="annotation-class-name"
                  ><strong>{{ item.name }}</strong
                  ><small v-if="item.description">{{ item.description }}</small></span
                >
                <span
                  class="annotation-class-count"
                  :title="`当前图片 ${categoryCounts.get(item.id) ?? 0} 个目标`"
                  >{{ categoryCounts.get(item.id) ?? 0 }}</span
                >
                <kbd v-if="categories.indexOf(item) < 9">{{ categories.indexOf(item) + 1 }}</kbd>
              </button>
              <template v-if="managingCategories">
                <NButton
                  quaternary
                  size="tiny"
                  :disabled="readonly || interaction"
                  :aria-label="`编辑类别 ${item.name}`"
                  @click="editCategory(item)"
                  ><Pencil :size="13"
                /></NButton>
                <NButton
                  quaternary
                  size="tiny"
                  :disabled="readonly || interaction"
                  :aria-label="`删除类别 ${item.name}`"
                  @click="deleteCategory(item)"
                  ><Trash2 :size="13"
                /></NButton>
              </template>
            </div>
            <p v-if="!visibleCategories.length" class="annotation-section-note">没有匹配的类别。</p>
          </div>
          <div v-if="managesProject(project)" class="annotation-category-actions">
            <NButton
              size="small"
              :type="!categories.length ? 'primary' : 'default'"
              :secondary="!categories.length"
              :disabled="readonly || interaction"
              @click="editCategory()"
              ><Plus :size="14" />添加类别</NButton
            ><NButton
              size="small"
              :disabled="readonly || interaction"
              @click="managingCategories = !managingCategories"
              >{{ managingCategories ? '完成管理' : '管理类别' }}</NButton
            >
          </div>
          <p v-if="!categories.length" class="annotation-category-hint">
            先添加一个类别，即可开始画框。
          </p>
        </section>
        <section class="annotation-inspector-section annotation-object-section">
          <div class="annotation-side-title">
            <h2>标注对象</h2>
            <span class="annotation-count" :title="'每张图片最多 2000 个目标'"
              >{{ draft.objects.length }} 个</span
            >
          </div>
          <div class="annotation-objects">
            <button
              v-for="(box, index) in draft.objects"
              :key="box.id"
              class="annotation-object"
              :class="{ active: box.id === selected }"
              :disabled="interaction || assisting || !!deletingImage || deletingBusy"
              @click="selected = box.id"
            >
              <span
                class="color-dot"
                :style="{ background: categories.find((c) => c.id === box.category_id)?.color }"
              /><span>{{ index + 1 }}. {{ categoryName(box.category_id) }}</span
              ><small
                >{{ current ? Math.round(box.width * current.width) : 0 }} ×
                {{ current ? Math.round(box.height * current.height) : 0 }}</small
              >
            </button>
            <div v-if="!draft.objects.length" class="annotation-object-empty">
              <SquareDashedMousePointer :size="26" :stroke-width="1.5" />
              <strong>{{ categories.length ? '当前图片还没有标注' : '从添加标注类别开始' }}</strong>
              <p>
                {{
                  categories.length
                    ? '选择类别，按 B 在画面上拖动画框；也可以使用辅助标注。'
                    : '类别用于说明框内是什么，例如 part、A01，再填写中文说明。'
                }}
              </p>
            </div>
          </div>
          <NButton
            v-if="draft.objects.length"
            size="small"
            :disabled="readonly || interaction || !chosen"
            @click="remove"
            ><Trash2 :size="15" />删除选中目标</NButton
          >
        </section>
        <section class="annotation-inspector-section">
          <div class="annotation-side-title">
            <h2>图片状态</h2>
            <span class="annotation-state-badge" :data-state="savedState">{{
              stateLabels[savedState]
            }}</span>
          </div>
          <p class="annotation-section-note">确认没有待识别目标时，标记为无目标。</p>
          <div class="annotation-state-actions">
            <NButton
              :disabled="readonly || interaction || conflict || !draft.objects.length"
              @click="clearDialog = true"
              >清空当前图片标注</NButton
            >
            <NButton
              :disabled="readonly || interaction || !current || !!draft.objects.length"
              aria-label="标记为无目标"
              aria-keyshortcuts="N"
              title="标记为无目标（N）"
              @click="finish('empty')"
              >标记为无目标 <kbd>N</kbd></NButton
            >
            <NButton
              :disabled="readonly || interaction || !current || !!draft.objects.length"
              @click="finish('unannotated')"
              >重置为未标注</NButton
            >
            <NButton
              v-if="managesProject(project)"
              type="error"
              secondary
              :disabled="readonly || interaction || conflict"
              aria-label="删除当前图片"
              aria-keyshortcuts="Shift+Delete"
              title="删除当前图片（Shift+Delete），需确认"
              @click="confirmImageDeletion"
              ><Trash2 :size="14" />删除当前图片 <kbd>Shift+Del</kbd></NButton
            >
          </div>
        </section>
        <details v-if="current" class="annotation-inspector-section annotation-image-details">
          <summary>
            <Film v-if="current.source_video" :size="14" /><ImageIcon v-else :size="14" />{{
              current.source_video ? '视频来源' : '图片信息'
            }}
          </summary>
          <p>{{ current.width }} × {{ current.height }} 像素</p>
          <p :title="current.source_video || current.filename">
            {{ current.source_video || current.filename }}
          </p>
          <div v-if="current.timestamp_seconds != null" class="annotation-frame-time">
            <span>视频时间</span><strong>{{ frameTime(current.timestamp_seconds) }}</strong>
          </div>
        </details>
        <div v-if="quality" class="annotation-progress">
          <div class="annotation-side-title">
            <strong>项目进度</strong><span>{{ progress }}%</span>
          </div>
          <div
            class="annotation-progress-track"
            role="progressbar"
            aria-label="项目标注进度"
            :aria-valuenow="confirmed"
            :aria-valuemin="0"
            :aria-valuemax="quality.total || 1"
          >
            <span :style="{ width: `${progress}%` }" />
          </div>
          <span>已处理 {{ confirmed }} / {{ quality.total }} 张</span>
          <span
            >已标注 {{ quality.states.completed }} · 无目标 {{ quality.states.empty }} · 未标注
            {{ quality.states.unannotated }}</span
          >
        </div>
      </aside>
    </div>
    <CategoryEditor
      v-if="categoryEditor !== undefined"
      :project-id="projectId"
      :category="categoryEditor"
      :categories="categories"
      @close="categoryEditor = undefined"
      @saved="categorySaved"
    />
    <AppDialog
      v-if="clearDialog"
      title="清空当前图片标注"
      :busy="clearBusy"
      @close="clearDialog = false"
    >
      <div class="dialog-body">
        <p>清空当前图片的全部目标框并恢复为未标注。历史数据集不变，本次工作台内可撤销。</p>
        <NAlert v-if="error" type="error">{{ error }}</NAlert>
      </div>
      <div class="dialog-footer">
        <NButton :disabled="clearBusy" @click="clearDialog = false">取消</NButton
        ><NButton
          type="primary"
          :disabled="clearBusy || conflict"
          :loading="clearBusy"
          @click="clearCurrent"
          >确认清空</NButton
        >
      </div>
    </AppDialog>
    <AppDialog
      v-if="deletingImage"
      title="删除当前图片"
      :busy="deletingBusy"
      @close="deletingImage = null"
    >
      <div class="dialog-body">
        <p>确定从项目移除「{{ deletingImage.filename }}」？</p>
        <p class="muted">
          图片及标注一起移入回收站，可恢复；历史数据集和验证报告保留。移除后打开相邻图片，暂不释放空间。
        </p>
        <p class="muted">图片仅从项目中移除，暂不释放存储空间，不影响电脑上的源文件。</p>
        <NAlert v-if="deleteError" type="error" :show-icon="false" role="alert">{{
          deleteError
        }}</NAlert>
      </div>
      <footer class="dialog-footer">
        <NButton :disabled="deletingBusy" @click="deletingImage = null">保留图片</NButton
        ><NButton
          type="error"
          :disabled="deletingBusy"
          :loading="deletingBusy"
          @click="deleteCurrentImage"
          >确认删除图片</NButton
        >
      </footer>
    </AppDialog>
    <AppDialog v-if="inheriting" title="沿用上一张标注" @close="inheriting = false">
      <div class="dialog-body">
        <p>
          将「{{ previousAnnotation?.filename }}」的
          {{ previousAnnotation?.objects.length }} 个目标沿用到当前图片？
        </p>
        <p class="muted">
          当前标注或无目标状态将被替换，可以撤销。按图片相对位置复制，请检查目标位置与类别。
        </p>
      </div>
      <footer class="dialog-footer">
        <NButton @click="inheriting = false">保留当前标注</NButton>
        <NButton type="primary" @click="applyPrevious">替换并沿用</NButton>
      </footer>
    </AppDialog>
    <CategoryDeleteDialog
      v-if="categoryDeleting"
      :project-id="projectId"
      :category="categoryDeleting"
      @close="categoryDeleting = null"
      @deleted="categoryDeleted"
    />
  </div>
</template>
