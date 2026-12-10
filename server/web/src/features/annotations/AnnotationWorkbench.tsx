import { Disclosure } from '../../components/Disclosure'
import { Flex, Typography, Card, Button } from 'antd'
import { ProgressTrack } from '../../components/ProgressTrack'

import {
  ArrowLeft,
  ChevronLeft,
  ChevronRight,
  Copy,
  Download,
  Film,
  Image as ImageIcon,
  PanelLeftClose,
  PanelLeftOpen,
  Pencil,
  Plus,
  Redo2,
  Save,
  ScanSearch,
  Search,
  SquareDashedMousePointer,
  Trash2,
  Undo2,
} from 'lucide-react'
import AppDialog from '../../components/AppDialog'
import {
  ActionButton,
  AlertBox,
  DynamicIcon,
  SelectInput,
  StatusTag,
  TextInput,
  useNotices,
} from '../../components/controls'
import PagePagination from '../../components/PagePagination'
import { message, request } from '../../lib/http'
import { activeRoute, beforeLeave, beforeUpdate, navigationService } from '../../lib/navigation'
import { afterMount, derive, observe, onDispose, state, view } from '../../lib/viewModel'
import { managesProject, platformAdmin, runsModels } from '../accounts/session'
import AIJobsDialog from '../ai/AIJobsDialog'
import {
  type Category,
  categoryLabel,
  type DataImage,
  getProject,
  imageUrl,
  type Page,
  type Project,
  projectPath,
} from '../projects/api'
import CategoryDeleteDialog from '../projects/CategoryDeleteDialog'
import CategoryEditor from '../projects/CategoryEditor'
import { rememberProject } from '../projects/navigation'
import AnnotationReview from '../validation/AnnotationReview'
import { type ReviewImage, reviewLabels } from '../validation/api'
import AnnotationCanvas from './AnnotationCanvas'
import { type AnnotationState, type Box, type Quality, stateLabels } from './api'
import AssistanceDialog from './AssistanceDialog'
import { useAnnotation } from './useAnnotation'
type WorkbenchImage = DataImage & { review?: ReviewImage['review'] }
type Props = {} & {}
export default view<Props>(() => {
  const route = activeRoute(),
    router = navigationService()
  const projectId = String(route.params.projectId)
  const notices = useNotices()
  const deletingImage = state<WorkbenchImage | null>(null),
    deletingBusy = state(false),
    deleteError = state('')
  const reviewRun = typeof route.query.review === 'string' ? route.query.review : ''
  const newIssuesBaseline =
    typeof route.query.new_issues_baseline === 'string'
      ? route.query.new_issues_baseline
      : undefined
  const clearDialog = state(false),
    clearBusy = state(false)
  const reviewBusy = state(false)
  const aiAssisting = state(false)
  const aiUpdated = state(false)
  const assisting = state(false),
    assistanceModel = state('')
  const project = state<Project>(),
    categories = state<Category[]>([]),
    images = state<WorkbenchImage[]>([])
  const current = state<WorkbenchImage | null>(null),
    category = state(''),
    search = state(''),
    filter = state(
      ['unannotated', 'completed', 'empty'].includes(String(route.query.state))
        ? String(route.query.state)
        : '',
    )
  const filesCollapsed = state(false)
  const imageList = state<HTMLDivElement>()
  observe(
    [() => current.value?.id, images, imageList, filesCollapsed],
    () => {
      const list = imageList.value
      const active = list?.querySelector<HTMLElement>('[aria-current="true"]')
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
  const previousAnnotation = state<{ imageId: string; filename: string; objects: Box[] } | null>(
    null,
  )
  const inheriting = state(false)
  const qualityFilter = state(route.query.quality === 'tiny' ? 'tiny' : '')
  const deletedImageIds = new Set<string>()
  const pageSize = state(48)
  const page = state(1),
    total = state(0),
    busy = state(true),
    failure = state(''),
    interaction = state(false)
  const quality = state<Quality>()
  const categoryEditor = state<Category | null | undefined>(),
    categoryDeleting = state<Category | null>(null),
    managingCategories = state(false)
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
  const readonly = derive(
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
  const reviewImage = derive<ReviewImage | null>(() =>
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
  const chosen = derive(() => draft.value.objects.find((box) => box.id === selected.value))
  const categorySearch = state('')
  const visibleCategories = derive(() =>
    categories.value.filter((item) =>
      categoryLabel(item).toLowerCase().includes(categorySearch.value.trim().toLowerCase()),
    ),
  )
  const categoryCounts = derive(() => {
    const counts = new Map<string, number>()
    for (const box of draft.value.objects)
      counts.set(box.category_id, (counts.get(box.category_id) ?? 0) + 1)
    return counts
  })
  const states = [
    { label: '全部图片', value: '' },
    ...Object.entries(stateLabels).map(([value, label]) => ({ value, label })),
  ]
  const pageCount = derive(() => Math.max(1, Math.ceil(total.value / pageSize.value)))
  const imagePosition = derive(() => {
    const index = images.value.findIndex((image) => image.id === current.value?.id)
    return index < 0 ? null : (page.value - 1) * pageSize.value + index + 1
  })
  const confirmed = derive(() =>
    quality.value ? quality.value.states.completed + quality.value.states.empty : 0,
  )
  const progress = derive(() =>
    quality.value?.total ? Math.round((confirmed.value / quality.value.total) * 100) : 0,
  )
  function frameTime(seconds: number) {
    const milliseconds = Math.round(seconds * 1000)
    return `${String(Math.floor(milliseconds / 60000)).padStart(2, '0')}:${String(Math.floor(milliseconds / 1000) % 60).padStart(2, '0')}.${String(milliseconds % 1000).padStart(3, '0')}`
  }
  const status = derive(() =>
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
    if (
      source.objects.some((box) => !categories.value.some((item) => item.id === box.category_id))
    ) {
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
    if (readonly.value || interaction.value || conflict.value || current.value?.id !== imageId)
      return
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
  beforeLeave(flush)
  beforeUpdate(flush)
  afterMount(() => {
    void initialize()
    window.addEventListener('keydown', key)
  })
  onDispose(() => {
    disposed = true
    window.removeEventListener('keydown', key)
  })
  const bindings = {
    reviewBusy,
    busy,
    interaction,
    project,
    current,
    saving,
    error,
    conflict,
    recovery,
    dirty,
    status,
    undoStack,
    readonly,
    redoStack,
    platformAdmin,
    previousAnnotation,
    chosen,
    aiAssisting,
    aiUpdated,
    assisting,
    categories,
    draft,
    assistanceModel,
    reviewImage,
    failure,
    localWarning,
    filesCollapsed,
    total,
    search,
    filter,
    qualityFilter,
    imageList,
    images,
    pageSize,
    page,
    category,
    selected,
    imagePosition,
    savedState,
    categorySearch,
    visibleCategories,
    categoryCounts,
    managingCategories,
    deletingImage,
    deletingBusy,
    clearDialog,
    quality,
    progress,
    confirmed,
    categoryEditor,
    clearBusy,
    deleteError,
    inheriting,
    categoryDeleting,
  }
  return () => {
    const reviewBusy = bindings.reviewBusy.value
    const busy = bindings.busy.value
    const interaction = bindings.interaction.value
    const project = bindings.project.value
    const current = bindings.current.value
    const saving = bindings.saving.value
    const error = bindings.error.value
    const conflict = bindings.conflict.value
    const recovery = bindings.recovery.value
    const status = bindings.status.value
    const undoStack = bindings.undoStack.value
    const readonly = bindings.readonly.value

    const redoStack = bindings.redoStack.value
    const platformAdmin = bindings.platformAdmin.value
    const previousAnnotation = bindings.previousAnnotation.value
    const chosen = bindings.chosen.value
    const aiAssisting = bindings.aiAssisting.value

    const assisting = bindings.assisting.value
    const categories = bindings.categories.value
    const draft = bindings.draft.value
    const assistanceModel = bindings.assistanceModel.value
    const reviewImage = bindings.reviewImage.value

    const failure = bindings.failure.value
    const localWarning = bindings.localWarning.value
    const filesCollapsed = bindings.filesCollapsed.value

    const total = bindings.total.value
    const search = bindings.search.value
    const filter = bindings.filter.value
    const qualityFilter = bindings.qualityFilter.value

    const images = bindings.images.value

    const pageSize = bindings.pageSize.value
    const page = bindings.page.value
    const category = bindings.category.value
    const selected = bindings.selected.value
    const imagePosition = bindings.imagePosition.value
    const savedState = bindings.savedState.value
    const categorySearch = bindings.categorySearch.value
    const visibleCategories = bindings.visibleCategories.value

    const categoryCounts = bindings.categoryCounts.value
    const managingCategories = bindings.managingCategories.value

    const deletingImage = bindings.deletingImage.value
    const deletingBusy = bindings.deletingBusy.value
    const clearDialog = bindings.clearDialog.value
    const quality = bindings.quality.value
    const progress = bindings.progress.value
    const confirmed = bindings.confirmed.value
    const categoryEditor = bindings.categoryEditor.value
    const clearBusy = bindings.clearBusy.value
    const deleteError = bindings.deleteError.value
    const inheriting = bindings.inheriting.value
    const categoryDeleting = bindings.categoryDeleting.value

    return (
      <>
        <Flex vertical gap="middle">
          <Flex align="center" justify="space-between" wrap gap="middle">
            <ActionButton
              quaternary
              aria-label={returnLabel}
              title={returnLabel}
              disabled={busy || interaction || reviewBusy}
              onClick={returnToList}
            >
              <ArrowLeft size={18} />
            </ActionButton>
            <div>
              <Typography.Title level={2} style={{ marginBlock: 0 }}>
                <strong title={project?.name}>{project?.name || '标注工作台'}</strong>
                <Typography.Text type="secondary">{'标注工作台'}</Typography.Text>
              </Typography.Title>
              <span title={current?.filename}>{current?.filename || '目标检测标注'}</span>
            </div>
            {project?.archived ? <StatusTag size="small">{'已归档 · 只读'}</StatusTag> : null}
            <span role="status">{current ? status : ''}</span>
            <Flex wrap gap="small" align="center">
              <ActionButton
                disabled={readonly || interaction || !undoStack.length}
                title="撤销 Ctrl+Z"
                aria-label="撤销标注"
                onClick={() => {
                  session.history('undo')
                }}
              >
                <Undo2 size={16} />
              </ActionButton>
              <ActionButton
                disabled={readonly || interaction || !redoStack.length}
                title="重做 Ctrl+Shift+Z"
                aria-label="重做标注"
                onClick={() => {
                  session.history('redo')
                }}
              >
                <Redo2 size={16} />
              </ActionButton>
            </Flex>
            <ActionButton
              disabled={readonly || interaction || !current || conflict}
              loading={saving}
              onClick={session.save}
            >
              <Save size={15} />
              {'保存'}
            </ActionButton>
            {platformAdmin ? (
              <ActionButton
                disabled={readonly || interaction || !current || conflict}
                onClick={assist}
              >
                <ScanSearch size={15} />
                {'辅助标注'}
              </ActionButton>
            ) : null}
            <ActionButton
              disabled={readonly || interaction || conflict || !previousAnnotation?.objects.length}
              aria-label="沿用上一张标注"
              aria-keyshortcuts="R"
              title={
                previousAnnotation
                  ? `沿用刚才离开的图片：${previousAnnotation.filename}（R）`
                  : '先标注一张图片，再切换到另一张使用（R）'
              }
              onClick={inheritPrevious}
            >
              <Copy size={15} />
              {'沿用上一张 '}
              <kbd>{'R'}</kbd>
            </ActionButton>
            {platformAdmin ? (
              <ActionButton
                disabled={readonly || interaction || !current || conflict}
                onClick={openAI}
              >
                {'AI 样例标注'}
              </ActionButton>
            ) : null}
            {platformAdmin ? (
              <ActionButton
                disabled={readonly || interaction || !chosen || conflict}
                onClick={referenceFromBox}
              >
                {'选中框设为样例'}
              </ActionButton>
            ) : null}
          </Flex>
          {aiAssisting && current ? (
            <AIJobsDialog
              projectId={projectId}
              imageIds={[current.id]}
              currentOnly
              onClose={closeAI}
              onSaved={() => {
                bindings.aiUpdated.value = true
              }}
            />
          ) : null}
          {assisting && current ? (
            <AssistanceDialog
              projectId={projectId}
              image={current}
              categories={categories}
              revision={session.revision.value}
              existing={draft.objects}
              modelId={assistanceModel}
              onClose={() => {
                bindings.assisting.value = false
              }}
              onAdopt={adoptAssistance}
            />
          ) : null}
          {reviewImage ? (
            <AnnotationReview
              projectId={projectId}
              image={reviewImage}
              revision={session.revision.value}
              readonly={readonly || interaction || !runsModels(project)}
              prepare={prepareReview}
              sourceCategory={
                typeof route.query.sourceCategory === 'string'
                  ? route.query.sourceCategory
                  : undefined
              }
              emptyDraft={!draft.objects.length}
              onNext={nextPendingReview}
              onBusy={(event) => {
                bindings.reviewBusy.value = event
              }}
              onUpdated={reviewUpdated}
              onReload={initialize}
            />
          ) : null}
          {failure ? (
            <AlertBox type="error" showIcon={false} role="alert">
              {failure}
              <ActionButton disabled={busy} onClick={initialize}>
                {'重新加载'}
              </ActionButton>
            </AlertBox>
          ) : null}
          {error || recovery || localWarning ? (
            <AlertBox type={error ? 'error' : 'warning'} showIcon={false} role="alert">
              {error ||
                (recovery
                  ? '发现上次未保存的本地草稿。请选择恢复，或导出后载入服务端版本。'
                  : localWarning)}
              {recovery && !conflict && !project?.archived && project?.access_role !== 'viewer' ? (
                <ActionButton onClick={session.resume}>{'恢复草稿'}</ActionButton>
              ) : null}
              {error && !conflict ? (
                <ActionButton disabled={saving || recovery} onClick={session.save}>
                  {'重试保存'}
                </ActionButton>
              ) : null}
              {conflict || recovery ? (
                <ActionButton onClick={session.download}>
                  <Download size={14} />
                  {'导出草稿'}
                </ActionButton>
              ) : null}
              {conflict || recovery ? (
                <ActionButton disabled={saving} onClick={session.reloadSaved}>
                  {'导出草稿并载入已保存版本'}
                </ActionButton>
              ) : null}
            </AlertBox>
          ) : null}
          <Flex wrap gap="small" align="start">
            <Card
              size="small"
              style={{
                flex: '0 1 clamp(190px, 15vw, 300px)',
                minWidth: 0,
                maxHeight: 'calc(100dvh - 248px)',
                overflow: 'auto',
              }}
            >
              <Flex wrap gap="small" align="center">
                <Typography.Title level={4} style={{ marginBlock: 0 }}>
                  {newIssuesBaseline && reviewRun
                    ? '新增问题图片'
                    : reviewRun
                      ? '本次复核图片'
                      : '图片列表'}
                </Typography.Title>
                <span>
                  {total.toLocaleString()}
                  {' 张'}
                </span>
                <ActionButton
                  quaternary
                  circle
                  size="small"
                  aria-label={filesCollapsed ? '展开图片列表' : '收起图片列表'}
                  title={filesCollapsed ? '展开图片列表' : '收起图片列表'}
                  aria-expanded={!filesCollapsed}
                  onClick={() => {
                    bindings.filesCollapsed.value = !filesCollapsed
                  }}
                >
                  <DynamicIcon icon={filesCollapsed ? PanelLeftOpen : PanelLeftClose} size={16} />
                </ActionButton>
              </Flex>
              <form
                onSubmit={(event) => {
                  event.preventDefault()
                  list()
                }}
              >
                <TextInput
                  value={search}
                  onUpdateValue={(value) => {
                    bindings.search.value = value
                  }}
                  placeholder="搜索文件名"
                  inputProps={{ 'aria-label': '搜索待标注图片' }}
                  disabled={busy || interaction}
                  prefix={
                    <>
                      <Search size={15} />
                    </>
                  }
                />
              </form>
              {!reviewRun ? (
                <SelectInput
                  value={filter}
                  options={states}
                  disabled={busy || interaction}
                  aria-label="标注状态筛选"
                  onUpdateValue={async (value: string) => {
                    if (await flush()) {
                      bindings.filter.value = value
                      await list()
                    }
                  }}
                />
              ) : null}
              {qualityFilter ? (
                <ActionButton
                  size="small"
                  disabled={busy}
                  onClick={async () => {
                    if (await flush()) {
                      bindings.qualityFilter.value = ''
                      await list()
                    }
                  }}
                >
                  {'异常小框筛选 · 清除'}
                </ActionButton>
              ) : null}
              <div
                style={{
                  overflowY: 'auto',
                  maxHeight: 'max(140px, calc(100dvh - 475px))',
                  overflowAnchor: 'none',
                }}
                ref={bindings.imageList.bind}
              >
                {(images ?? []).map((image, index) => (
                  <Button
                    type="text"
                    htmlType="button"
                    key={image.id}
                    disabled={busy || interaction}
                    aria-label={`标注图片 ${image.filename}`}
                    aria-current={current?.id === image.id ? 'true' : undefined}
                    title={image.filename}
                    onClick={() => {
                      open(image)
                    }}
                    style={{ width: '100%', height: 'auto', whiteSpace: 'normal' }}
                  >
                    <img
                      width={64}
                      height={48}
                      style={{ objectFit: 'contain' }}
                      src={imageUrl(projectId, image.id, 'thumbnail')}
                      alt=""
                      loading="lazy"
                    />
                    <span>
                      <strong>
                        {image.timestamp_seconds != null
                          ? frameTime(image.timestamp_seconds)
                          : image.filename}
                      </strong>
                      {image.timestamp_seconds != null ? <span>{image.filename}</span> : null}
                      <Typography.Text type="secondary">
                        <span data-state={image.annotation_state || 'unannotated'} />
                        {image.review
                          ? reviewLabels[image.review.status]
                          : stateLabels[image.annotation_state || 'unannotated']}
                        <span>{String((page - 1) * pageSize + index + 1).padStart(3, '0')}</span>
                      </Typography.Text>
                    </span>
                  </Button>
                ))}
                {!busy && !images.length ? <p>{'没有匹配的图片。'}</p> : null}
              </div>
              <PagePagination
                page={page}
                pageSize={pageSize}
                total={total}
                busy={busy || interaction}
                onChange={(event) => {
                  list(event)
                }}
                onSizeChange={(event) => {
                  list(1, false, null, 'first', event)
                }}
              />
            </Card>
            <section style={{ flex: '5 1 420px', minWidth: 0 }}>
              {current ? (
                <AnnotationCanvas
                  key={current.id}
                  src={imageUrl(projectId, current.id, 'original')}
                  width={current.width}
                  height={current.height}
                  boxes={draft.objects}
                  categories={categories}
                  category={category}
                  selected={selected}
                  readonly={readonly}
                  onChange={change}
                  onSelect={(event) => {
                    bindings.selected.value = event
                  }}
                  onInteraction={(event) => {
                    bindings.interaction.value = event
                  }}
                  onCategory={changeCategory}
                />
              ) : (
                <Card size="small">
                  <Typography.Title level={4} style={{ marginBlock: 0 }}>
                    {busy ? '正在加载…' : '选择图片开始标注'}
                  </Typography.Title>
                  <p>{'先导入图片并配置类别，再在这里绘制目标框。'}</p>
                </Card>
              )}
              <div>
                <ActionButton
                  disabled={busy || interaction || !current}
                  onClick={() => {
                    adjacent(-1)
                  }}
                >
                  <ChevronLeft size={15} />
                  {'上一张 '}
                  <kbd>{'A'}</kbd>
                </ActionButton>
                {current ? (
                  <span>
                    {imagePosition ? (
                      <span>
                        {imagePosition}
                        {' / '}
                        {total}
                      </span>
                    ) : null}
                    <span data-state={savedState}>{stateLabels[savedState]}</span>
                    <span>
                      {draft.objects.length}
                      {' 个目标'}
                    </span>
                  </span>
                ) : null}
                <ActionButton
                  disabled={busy || interaction || !current}
                  onClick={() => {
                    adjacent(1)
                  }}
                >
                  {'下一张 '}
                  <kbd>{'D'}</kbd>
                  <ChevronRight size={15} />
                </ActionButton>
              </div>
            </section>
            <Card
              size="small"
              style={{
                flex: '0 1 clamp(190px, 15vw, 300px)',
                minWidth: 0,
                maxHeight: 'calc(100dvh - 248px)',
                overflow: 'auto',
              }}
            >
              <Flex vertical gap="middle">
                <Flex wrap gap="small" align="center">
                  <Typography.Title level={4} style={{ marginBlock: 0 }}>
                    {chosen ? '目标类别' : '绘制类别'}
                  </Typography.Title>
                  <span>{'快捷键 1–9'}</span>
                </Flex>
                {chosen ? <p>{' 点击类别可修改选中目标；未选中目标时设置绘制类别。 '}</p> : null}
                {categories.length > 8 || categorySearch ? (
                  <TextInput
                    value={categorySearch}
                    onUpdateValue={(value) => {
                      bindings.categorySearch.value = value
                    }}
                    size="small"
                    placeholder="搜索类别"
                    inputProps={{ 'aria-label': '搜索标注类别' }}
                  />
                ) : null}
                {categories.length ? (
                  <div role="group" aria-label="当前标注类别">
                    {(visibleCategories ?? []).map((item) => (
                      <div key={item.id}>
                        <Button
                          aria-label={`选择类别 ${categoryLabel(item)}`}
                          aria-pressed={(chosen?.category_id || category) === item.id}
                          disabled={readonly || interaction}
                          title={categoryLabel(item)}
                          onClick={() => {
                            changeCategory(item.id)
                          }}
                        >
                          <span style={Object.assign({}, { background: item.color })} />
                          <span>
                            <strong>{item.name}</strong>
                            {item.description ? (
                              <Typography.Text type="secondary">{item.description}</Typography.Text>
                            ) : null}
                          </span>
                          <span title={`当前图片 ${categoryCounts.get(item.id) ?? 0} 个目标`}>
                            {categoryCounts.get(item.id) ?? 0}
                          </span>
                          {categories.indexOf(item) < 9 ? (
                            <kbd>{categories.indexOf(item) + 1}</kbd>
                          ) : null}
                        </Button>
                        {managingCategories ? (
                          <>
                            <ActionButton
                              quaternary
                              size="tiny"
                              disabled={readonly || interaction}
                              aria-label={`编辑类别 ${item.name}`}
                              onClick={() => {
                                editCategory(item)
                              }}
                            >
                              <Pencil size={13} />
                            </ActionButton>
                            <ActionButton
                              quaternary
                              size="tiny"
                              disabled={readonly || interaction}
                              aria-label={`删除类别 ${item.name}`}
                              onClick={() => {
                                deleteCategory(item)
                              }}
                            >
                              <Trash2 size={13} />
                            </ActionButton>
                          </>
                        ) : null}
                      </div>
                    ))}
                    {!visibleCategories.length ? <p>{'没有匹配的类别。'}</p> : null}
                  </div>
                ) : null}
                {managesProject(project) ? (
                  <div>
                    <ActionButton
                      size="small"
                      type={!categories.length ? 'primary' : 'default'}
                      secondary={!categories.length}
                      disabled={readonly || interaction}
                      onClick={() => {
                        editCategory()
                      }}
                    >
                      <Plus size={14} />
                      {'添加类别'}
                    </ActionButton>
                    <ActionButton
                      size="small"
                      disabled={readonly || interaction}
                      onClick={() => {
                        bindings.managingCategories.value = !managingCategories
                      }}
                    >
                      {managingCategories ? '完成管理' : '管理类别'}
                    </ActionButton>
                  </div>
                ) : null}
                {!categories.length ? <p>{' 先添加一个类别，即可开始画框。 '}</p> : null}
              </Flex>
              <Flex vertical gap="middle">
                <Flex wrap gap="small" align="center">
                  <Typography.Title level={4} style={{ marginBlock: 0 }}>
                    {'标注对象'}
                  </Typography.Title>
                  <span title={'每张图片最多 2000 个目标'}>
                    {draft.objects.length}
                    {' 个'}
                  </span>
                </Flex>
                <div>
                  {(draft.objects ?? []).map((box, index) => (
                    <Button
                      type="text"
                      key={box.id}
                      disabled={interaction || assisting || !!deletingImage || deletingBusy}
                      onClick={() => {
                        bindings.selected.value = box.id
                      }}
                    >
                      <span
                        style={Object.assign(
                          {},
                          { background: categories.find((c) => c.id === box.category_id)?.color },
                        )}
                      />
                      <span>
                        {index + 1}
                        {'. '}
                        {categoryName(box.category_id)}
                      </span>
                      <Typography.Text type="secondary">
                        {current ? Math.round(box.width * current.width) : 0}
                        {' × '}
                        {current ? Math.round(box.height * current.height) : 0}
                      </Typography.Text>
                    </Button>
                  ))}
                  {!draft.objects.length ? (
                    <div>
                      <SquareDashedMousePointer size={26} strokeWidth={1.5} />
                      <strong>
                        {categories.length ? '当前图片还没有标注' : '从添加标注类别开始'}
                      </strong>
                      <p>
                        {categories.length
                          ? '选择类别，按 B 在画面上拖动画框；也可以使用辅助标注。'
                          : '类别用于说明框内是什么，例如 part、A01，再填写中文说明。'}
                      </p>
                    </div>
                  ) : null}
                </div>
                {draft.objects.length ? (
                  <ActionButton
                    size="small"
                    disabled={readonly || interaction || !chosen}
                    onClick={remove}
                  >
                    <Trash2 size={15} />
                    {'删除选中目标'}
                  </ActionButton>
                ) : null}
              </Flex>
              <Flex vertical gap="middle">
                <Flex wrap gap="small" align="center">
                  <Typography.Title level={4} style={{ marginBlock: 0 }}>
                    {'图片状态'}
                  </Typography.Title>
                  <span data-state={savedState}>{stateLabels[savedState]}</span>
                </Flex>
                <p>{'确认没有待识别目标时，标记为无目标。'}</p>
                <div>
                  <ActionButton
                    disabled={readonly || interaction || conflict || !draft.objects.length}
                    onClick={() => {
                      bindings.clearDialog.value = true
                    }}
                  >
                    {'清空当前图片标注'}
                  </ActionButton>
                  <ActionButton
                    disabled={readonly || interaction || !current || !!draft.objects.length}
                    aria-label="标记为无目标"
                    aria-keyshortcuts="N"
                    title="标记为无目标（N）"
                    onClick={() => {
                      finish('empty')
                    }}
                  >
                    {'标记为无目标 '}
                    <kbd>{'N'}</kbd>
                  </ActionButton>
                  <ActionButton
                    disabled={readonly || interaction || !current || !!draft.objects.length}
                    onClick={() => {
                      finish('unannotated')
                    }}
                  >
                    {'重置为未标注'}
                  </ActionButton>
                  {managesProject(project) ? (
                    <ActionButton
                      type="error"
                      secondary
                      disabled={readonly || interaction || conflict}
                      aria-label="删除当前图片"
                      aria-keyshortcuts="Shift+Delete"
                      title="删除当前图片（Shift+Delete），需确认"
                      onClick={confirmImageDeletion}
                    >
                      <Trash2 size={14} />
                      {'删除当前图片 '}
                      <kbd>{'Shift+Del'}</kbd>
                    </ActionButton>
                  ) : null}
                </div>
              </Flex>
              {current ? (
                <Disclosure
                  label={
                    <>
                      {current.source_video ? <Film size={14} /> : <ImageIcon size={14} />}
                      {current.source_video ? '视频来源' : '图片信息'}
                    </>
                  }
                >
                  <p>
                    {current.width}
                    {' × '}
                    {current.height}
                    {' 像素'}
                  </p>
                  <p title={current.source_video || current.filename}>
                    {current.source_video || current.filename}
                  </p>
                  {current.timestamp_seconds != null ? (
                    <div>
                      <span>{'视频时间'}</span>
                      <strong>{frameTime(current.timestamp_seconds)}</strong>
                    </div>
                  ) : null}
                </Disclosure>
              ) : null}
              {quality ? (
                <div>
                  <Flex wrap gap="small" align="center">
                    <strong>{'项目进度'}</strong>
                    <span>
                      {progress}
                      {'%'}
                    </span>
                  </Flex>
                  <ProgressTrack
                    variant="determinate"
                    value={progress}
                    aria-label="项目标注进度"
                    aria-valuemin={0}
                    aria-valuemax={quality.total || 1}
                    aria-valuenow={confirmed}
                    aria-valuetext={`已处理 ${confirmed} / ${quality.total} 张`}
                  />
                  <span>
                    {'已处理 '}
                    {confirmed}
                    {' / '}
                    {quality.total}
                    {' 张'}
                  </span>
                  <span>
                    {'已标注 '}
                    {quality.states.completed}
                    {' · 无目标 '}
                    {quality.states.empty}
                    {' · 未标注 '}
                    {quality.states.unannotated}
                  </span>
                </div>
              ) : null}
            </Card>
          </Flex>
          {categoryEditor !== undefined ? (
            <CategoryEditor
              projectId={projectId}
              category={categoryEditor}
              categories={categories}
              onClose={() => {
                bindings.categoryEditor.value = undefined
              }}
              onSaved={categorySaved}
            />
          ) : null}
          {clearDialog ? (
            <AppDialog
              title="清空当前图片标注"
              busy={clearBusy}
              onClose={() => {
                bindings.clearDialog.value = false
              }}
            >
              <Flex vertical gap="middle">
                <p>
                  {'清空当前图片的全部目标框并恢复为未标注。历史数据集不变，本次工作台内可撤销。'}
                </p>
                {error ? <AlertBox type="error">{error}</AlertBox> : null}
              </Flex>
              <Flex justify="end" wrap gap="small" style={{ marginBlockStart: 16 }}>
                <ActionButton
                  disabled={clearBusy}
                  onClick={() => {
                    bindings.clearDialog.value = false
                  }}
                >
                  {'取消'}
                </ActionButton>
                <ActionButton
                  type="primary"
                  disabled={clearBusy || conflict}
                  loading={clearBusy}
                  onClick={clearCurrent}
                >
                  {'确认清空'}
                </ActionButton>
              </Flex>
            </AppDialog>
          ) : null}
          {deletingImage ? (
            <AppDialog
              title="删除当前图片"
              busy={deletingBusy}
              onClose={() => {
                bindings.deletingImage.value = null
              }}
            >
              <Flex vertical gap="middle">
                <p>
                  {'确定从项目移除「'}
                  {deletingImage.filename}
                  {'」？'}
                </p>
                <p>
                  {
                    ' 图片及标注一起移入回收站，可恢复；历史数据集和验证报告保留。移除后打开相邻图片，暂不释放空间。 '
                  }
                </p>
                <p>{'图片仅从项目中移除，暂不释放存储空间，不影响电脑上的源文件。'}</p>
                {deleteError ? (
                  <AlertBox type="error" showIcon={false} role="alert">
                    {deleteError}
                  </AlertBox>
                ) : null}
              </Flex>
              <Flex justify="end" wrap gap="small" style={{ marginBlockStart: 16 }}>
                <ActionButton
                  disabled={deletingBusy}
                  onClick={() => {
                    bindings.deletingImage.value = null
                  }}
                >
                  {'保留图片'}
                </ActionButton>
                <ActionButton
                  type="error"
                  disabled={deletingBusy}
                  loading={deletingBusy}
                  onClick={deleteCurrentImage}
                >
                  {'确认删除图片'}
                </ActionButton>
              </Flex>
            </AppDialog>
          ) : null}
          {inheriting ? (
            <AppDialog
              title="沿用上一张标注"
              onClose={() => {
                bindings.inheriting.value = false
              }}
            >
              <Flex vertical gap="middle">
                <p>
                  {' 将「'}
                  {previousAnnotation?.filename}
                  {'」的 '}
                  {previousAnnotation?.objects.length}
                  {' 个目标沿用到当前图片？ '}
                </p>
                <p>
                  {
                    ' 当前标注或无目标状态将被替换，可以撤销。按图片相对位置复制，请检查目标位置与类别。 '
                  }
                </p>
              </Flex>
              <Flex justify="end" wrap gap="small" style={{ marginBlockStart: 16 }}>
                <ActionButton
                  onClick={() => {
                    bindings.inheriting.value = false
                  }}
                >
                  {'保留当前标注'}
                </ActionButton>
                <ActionButton type="primary" onClick={applyPrevious}>
                  {'替换并沿用'}
                </ActionButton>
              </Flex>
            </AppDialog>
          ) : null}
          {categoryDeleting ? (
            <CategoryDeleteDialog
              projectId={projectId}
              category={categoryDeleting}
              onClose={() => {
                bindings.categoryDeleting.value = null
              }}
              onDeleted={categoryDeleted}
            />
          ) : null}
        </Flex>
      </>
    )
  }
})
