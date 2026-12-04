<script setup lang="ts">
import { platformAdmin, managesProject } from '../accounts/session'
import {
  NButton,
  NButtonGroup,
  NAlert,
  NCheckbox,
  NInput,
  NInputGroup,
  NPopover,
  NSelect,
  useMessage,
} from 'naive-ui'
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate, useRoute } from 'vue-router'
import { Images, Search, Trash2, Maximize2, LayoutGrid, Grid3X3, Eraser } from '@lucide/vue'
import AppDialog from '../../components/AppDialog.vue'
import PagePagination from '../../components/PagePagination.vue'
import ImagePreviewDialog from './ImagePreviewDialog.vue'
import { stateLabels } from '../annotations/api'
import { message, request } from '../../lib/http'
import { useImageMarquee } from './useImageMarquee'
import AIJobsDialog from '../ai/AIJobsDialog.vue'
import { openAssistant } from '../assistant/state'
const aiImages = ref<string[]>()
import {
  imageUrl,
  projectPath,
  type DataImage,
  type ImportBatch,
  type Page,
  type Project,
} from './api'

const props = defineProps<{ project: Project }>()
const emit = defineEmits<{ changed: [] }>()
const notices = useMessage()
const route = useRoute()
const compact = ref(false)
const items = ref<DataImage[]>([]),
  batches = ref<ImportBatch[]>([]),
  total = ref(0),
  page = ref(1),
  pageSize = ref(48)
const annotationState = ref('')
const appliedSearch = ref('')
const search = ref(''),
  batch = ref(typeof route.query.batch === 'string' ? route.query.batch : ''),
  loading = ref(true),
  error = ref(''),
  busy = ref(false)
const preview = ref<DataImage | null>(null),
  removing = ref<DataImage[] | null>(null),
  actionError = ref('')
interface DeleteResult {
  deleted_ids: string[]
  already_deleted_ids: string[]
  skipped: { id: string; filename: string; reason: string }[]
}
const selected = ref<string[]>([])
interface ClearResult {
  cleared_ids: string[]
  skipped: { id: string; reason: string }[]
}
const clearing = ref<{ request_id: string; images: DataImage[] } | null>(null)
const clearResult = ref<ClearResult>()
const result = ref<DeleteResult>()
const locked = computed(
  () => busy.value || !!removing.value || !!clearing.value || aiImages.value !== undefined,
)
const grid = ref<HTMLElement>()
const {
  rectangle,
  start: startMarquee,
  click: marqueeClick,
  cancel: cancelMarquee,
} = useImageMarquee(
  grid,
  selected,
  () =>
    !loading.value &&
    !locked.value &&
    !preview.value &&
    !(props.project.archived || !managesProject(props.project)),
)
const rectangleStyle = computed(() =>
  rectangle.value
    ? {
        left: `${rectangle.value.left}px`,
        top: `${rectangle.value.top}px`,
        width: `${rectangle.value.width}px`,
        height: `${rectangle.value.height}px`,
      }
    : undefined,
)
const previewIndex = computed(() => items.value.findIndex((item) => item.id === preview.value?.id))
async function stepPreview(offset: number) {
  const origin = preview.value
  if (!origin || loading.value || previewIndex.value < 0) return
  const next = previewIndex.value + offset
  const item = items.value[next]
  if (item) {
    preview.value = item
    return
  }
  const target = page.value + offset
  if (target < 1 || target > Math.ceil(total.value / pageSize.value)) return
  const loaded = await load(target, appliedSearch.value)
  if (preview.value !== origin) return
  if (loaded) preview.value = (offset > 0 ? loaded[0] : loaded.at(-1)) ?? null
  else if (error.value) notices.error(error.value)
}
function openPreview(item: DataImage, event: MouseEvent) {
  if (
    (event.ctrlKey || event.metaKey || event.shiftKey) &&
    !(props.project.archived || !managesProject(props.project))
  ) {
    select(item.id, event.shiftKey || !selected.value.includes(item.id))
  } else preview.value = item
}
const allSelected = computed(
  () => !!items.value.length && selected.value.length === items.value.length,
)
function select(id: string, checked: boolean) {
  if (loading.value || locked.value || props.project.archived || !managesProject(props.project))
    return
  selected.value = checked
    ? [...new Set([...selected.value, id])]
    : selected.value.filter((value) => value !== id)
}
let controller: AbortController | undefined
const batchOptions = computed(() => [
  { label: '全部导入批次', value: '' },
  ...batches.value.map((item) => ({ label: item.name, value: item.id })),
])
function confirmRemove(images: DataImage[]) {
  if (
    locked.value ||
    loading.value ||
    props.project.archived ||
    !managesProject(props.project) ||
    !images.length
  )
    return
  removing.value = [...images]
  preview.value = null
  result.value = undefined
  actionError.value = ''
}
function confirmClear() {
  if (locked.value || loading.value || props.project.archived || !managesProject(props.project))
    return
  const images = items.value.filter((item) => selected.value.includes(item.id))
  if (!images.length) return
  if (
    images.some(
      (item) => !Number.isInteger(item.annotation_revision) || item.annotation_revision! < 0,
    )
  ) {
    notices.error('图片标注版本信息缺失，请刷新页面后重试。')
    return
  }
  clearing.value = { request_id: crypto.randomUUID(), images: images.map((item) => ({ ...item })) }
  clearResult.value = undefined
  actionError.value = ''
  preview.value = null
}
async function clearAnnotations() {
  if (
    !clearing.value ||
    busy.value ||
    clearResult.value ||
    props.project.archived ||
    !managesProject(props.project)
  )
    return
  busy.value = true
  actionError.value = ''
  try {
    const selection = clearing.value
    const outcome = await request<ClearResult>(
      `${projectPath(props.project.id)}/images/bulk-clear-annotations`,
      {
        method: 'POST',
        body: JSON.stringify({
          request_id: selection.request_id,
          images: selection.images.map((item) => ({
            image_id: item.id,
            revision: item.annotation_revision,
          })),
        }),
      },
    )
    clearResult.value = outcome
    if (!outcome.skipped.length) {
      notices.success(`已清空 ${outcome.cleared_ids.length} 张图片的标注，并恢复为未标注`)
      clearing.value = null
    }
    preview.value = null
    await load(page.value)
    emit('changed')
  } catch (cause) {
    actionError.value = message(cause)
  } finally {
    busy.value = false
  }
}
async function load(target = 1, filename = search.value): Promise<DataImage[] | undefined> {
  controller?.abort()
  const current = new AbortController()
  controller = current
  loading.value = true
  selected.value = []
  error.value = ''
  try {
    const query = new URLSearchParams({
      search: filename,
      annotation_state: annotationState.value,
      batch_id: batch.value,
      page: String(target),
      page_size: String(pageSize.value),
    })
    const result = await request<Page<DataImage>>(
      `${projectPath(props.project.id)}/images?${query}`,
      { signal: current.signal },
    )
    if (current.signal.aborted) return
    page.value = target
    appliedSearch.value = filename
    items.value = result.items
    total.value = result.total
    if (!result.items.length && target > 1) {
      return await load(target - 1, filename)
    }
    return result.items
  } catch (cause) {
    if (!current.signal.aborted) error.value = message(cause)
  } finally {
    if (!current.signal.aborted) loading.value = false
  }
}
function aiSaved() {
  void load(page.value)
  emit('changed')
}
async function remove() {
  if (
    !removing.value ||
    busy.value ||
    result.value ||
    props.project.archived ||
    !managesProject(props.project)
  )
    return
  busy.value = true
  actionError.value = ''
  try {
    const images = removing.value
    let outcome: DeleteResult
    if (images.length === 1) {
      await request(`${projectPath(props.project.id)}/images/${images[0]!.id}`, {
        method: 'DELETE',
      })
      outcome = { deleted_ids: [images[0]!.id], already_deleted_ids: [], skipped: [] }
    } else {
      outcome = await request<DeleteResult>(`${projectPath(props.project.id)}/images/bulk-delete`, {
        method: 'POST',
        body: JSON.stringify({ image_ids: images.map((item) => item.id) }),
      })
    }
    result.value = outcome
    if (!outcome.skipped.length) {
      notices.success(
        `已移除 ${outcome.deleted_ids.length + outcome.already_deleted_ids.length} 张图片`,
      )
      removing.value = null
    }
    preview.value = null
    await load(page.value)
    emit('changed')
  } catch (cause) {
    actionError.value = message(cause)
  } finally {
    busy.value = false
  }
}
onMounted(async () => {
  void load()
  try {
    batches.value = await request<ImportBatch[]>(`${projectPath(props.project.id)}/imports`)
  } catch {
    /* Image browsing remains available when batch filters cannot load. */
  }
})
onUnmounted(() => controller?.abort())
onBeforeRouteLeave(() => !busy.value)
onBeforeRouteUpdate(() => !busy.value)
</script>
<template>
  <div class="image-toolbar">
    <div class="image-filters">
      <NSelect
        v-model:value="batch"
        class="batch-filter"
        size="small"
        aria-label="筛选导入批次"
        :options="batchOptions"
        filterable
        :disabled="locked"
        @update:value="load()"
      />
      <NSelect
        v-model:value="annotationState"
        class="annotation-filter"
        size="small"
        aria-label="筛选标注状态"
        :options="[
          { value: '', label: '全部标注状态' },
          ...Object.entries(stateLabels).map(([value, label]) => ({ value, label })),
        ]"
        :disabled="locked"
        @update:value="load()"
      />
      <form class="search-field" role="search" @submit.prevent="!locked && load()">
        <NInputGroup
          ><NInput
            v-model:value="search"
            size="small"
            :disabled="locked"
            :input-props="{ 'aria-label': '搜索图片' }"
            placeholder="按文件名搜索"
            ><template #prefix><Search :size="16" /></template></NInput
          ><NButton size="small" attr-type="submit" :disabled="locked">搜索</NButton></NInputGroup
        >
      </form>
      <NButtonGroup aria-label="图片排列密度">
        <NButton
          size="small"
          :type="!compact ? 'primary' : 'default'"
          :secondary="!compact"
          aria-label="标准网格"
          title="标准网格"
          :aria-pressed="!compact"
          @click="compact = false"
          ><LayoutGrid :size="15"
        /></NButton>
        <NButton
          size="small"
          :type="compact ? 'primary' : 'default'"
          :secondary="compact"
          aria-label="紧凑网格"
          title="紧凑网格"
          :aria-pressed="compact"
          @click="compact = true"
          ><Grid3X3 :size="15"
        /></NButton>
      </NButtonGroup>
    </div>
  </div>
  <div
    v-if="!(project.archived || !managesProject(project)) && items.length && !error"
    class="image-selection-bar"
  >
    <NCheckbox
      :checked="allSelected"
      :indeterminate="!!selected.length && !allSelected"
      :disabled="loading || locked"
      @update:checked="selected = $event ? items.map((item) => item.id) : []"
      >全选当前页</NCheckbox
    >
    <span class="muted"
      >已选 {{ selected.length }} 张<span v-if="selected.length"> · 翻页后清空</span></span
    >
    <template v-if="selected.length">
      <NButton
        v-if="platformAdmin"
        size="small"
        :disabled="
          !selected.length || locked || loading || project.archived || !managesProject(project)
        "
        @click="aiImages = [...selected]"
        >AI 辅助标注</NButton
      >
      <NButton
        v-if="platformAdmin"
        size="small"
        :disabled="!selected.length || selected.length > 50 || locked || loading"
        @click="openAssistant(project.id, selected)"
        >交给 AI 助手</NButton
      >

      <NButton size="small" :disabled="!selected.length || locked || loading" @click="selected = []"
        >取消选择</NButton
      >
      <NButton
        size="small"
        type="error"
        secondary
        :disabled="!selected.length || locked || loading"
        @click="confirmRemove(items.filter((item) => selected.includes(item.id)))"
        ><Trash2 :size="14" />批量删除</NButton
      >
      <NButton size="small" :disabled="!selected.length || locked || loading" @click="confirmClear">
        <Eraser :size="14" />批量清空标注
      </NButton>
    </template>
    <NPopover trigger="click" placement="bottom-end">
      <template #trigger><NButton quaternary size="small">框选快捷键</NButton></template>
      拖动鼠标框选 · Ctrl / ⌘ 切换选择 · Shift 追加 · Esc 撤销最近一次框选
    </NPopover>
  </div>
  <NAlert v-if="error" class="feedback" type="error" :show-icon="false" role="alert">
    {{ error }} <NButton @click="load(page)">重试</NButton>
  </NAlert>
  <div v-if="loading" class="loading-state">正在加载图片…</div>
  <div v-else-if="!error && !items.length" class="empty-state">
    <Images :size="36" />
    <h2>{{ search || batch || annotationState ? '没有匹配的图片' : '项目中还没有图片' }}</h2>
    <p>
      {{
        search || batch || annotationState
          ? '请调整文件名、导入批次或标注状态。'
          : '可导入图片，或从视频中抽帧生成图片。'
      }}
    </p>
    <RouterLink
      v-if="
        !(project.archived || !managesProject(project)) && !search && !batch && !annotationState
      "
      v-slot="{ href, navigate }"
      custom
      :to="`/projects/${project.id}/imports`"
      ><NButton tag="a" type="primary" :href="href" @click="navigate"
        >导入第一批数据</NButton
      ></RouterLink
    >
  </div>
  <div
    v-else-if="!error"
    ref="grid"
    class="image-grid"
    :class="{ 'is-compact': compact, 'is-selecting': rectangle }"
    @pointerdown="startMarquee"
    @click.capture="marqueeClick"
    @dragstart.prevent
    @contextmenu="cancelMarquee"
  >
    <div
      v-for="item in items"
      :key="item.id"
      :data-image-id="item.id"
      class="image-card"
      :class="{ 'is-selected': selected.includes(item.id) }"
    >
      <div v-if="!(project.archived || !managesProject(project))" class="image-selection">
        <NCheckbox
          :checked="selected.includes(item.id)"
          :disabled="locked"
          :aria-label="`选择图片 ${item.filename}`"
          @update:checked="select(item.id, $event)"
        />
      </div>
      <button
        class="image-preview"
        :aria-label="`查看图片 ${item.filename}`"
        @click="openPreview(item, $event)"
      >
        <img
          :src="imageUrl(project.id, item.id, 'thumbnail')"
          :alt="item.filename"
          loading="lazy"
        /><span><Maximize2 :size="18" /></span>
      </button>
      <div class="image-info">
        <strong :title="item.filename">{{ item.filename }}</strong>
        <div>
          <small>{{ item.width }} × {{ item.height }}</small
          ><small>{{ stateLabels[item.annotation_state || 'unannotated'] }}</small
          ><NButton
            v-if="!(project.archived || !managesProject(project))"
            class="image-delete"
            quaternary
            size="small"
            :aria-label="`删除图片 ${item.filename}`"
            :disabled="locked"
            title="删除图片"
            @click="confirmRemove([item])"
          >
            <Trash2 :size="14" />
          </NButton>
        </div>
      </div>
    </div>
    <div v-if="rectangle" class="image-marquee" :style="rectangleStyle" aria-hidden="true" />
  </div>
  <PagePagination
    v-if="total && !error"
    :page="page"
    :page-size="pageSize"
    :total="total"
    :busy="loading || locked"
    @change="load"
    @size-change="
      ($event) => {
        pageSize = $event
        load(1)
      }
    "
  />
  <ImagePreviewDialog
    v-if="preview"
    :project="project"
    :image="preview"
    :position="(page - 1) * pageSize + previewIndex + 1"
    :total="total"
    :busy="loading"
    @step="stepPreview"
    @close="preview = null"
    @remove="confirmRemove([preview])"
  />
  <AppDialog
    v-if="removing"
    :title="removing.length > 1 ? '批量删除图片' : '删除图片'"
    :busy="busy"
    @close="removing = null"
    ><div class="dialog-body">
      <template v-if="!result">
        <p>
          {{
            removing.length === 1
              ? `确定从当前项目移除「${removing[0]!.filename}」？`
              : `确定从当前项目移除所选的 ${removing.length} 张图片？`
          }}
        </p>
        <p class="muted">
          图片及标注将一起移入回收站，可恢复。旧数据集和验证报告保持不变；正在执行的任务占用图片时会跳过。
        </p>
        <p class="muted">
          移入回收站不会释放空间。可在图片回收站永久删除无历史引用的图片；电脑上的源文件不受影响。
        </p>
        <ul v-if="removing.length > 1" class="image-removal-list">
          <li v-for="item in removing" :key="item.id">{{ item.filename }}</li>
        </ul>
      </template>
      <template v-else>
        <NAlert type="warning" :show-icon="false"
          >已删除 {{ result.deleted_ids.length }} 张，已被移除
          {{ result.already_deleted_ids.length }} 张，未删除
          {{ result.skipped.length }} 张。</NAlert
        >
        <ul class="image-removal-list">
          <li v-for="item in result.skipped" :key="item.id">
            <strong>{{ item.filename || '图片不存在或不属于当前项目' }}</strong>
            <p>{{ item.reason }}</p>
          </li>
        </ul>
      </template>
      <NAlert v-if="actionError" class="feedback" type="error" :show-icon="false" role="alert">{{
        actionError
      }}</NAlert>
    </div>
    <footer class="dialog-footer">
      <NButton :disabled="busy" @click="removing = null">{{ result ? '关闭' : '保留图片' }}</NButton
      ><NButton v-if="!result" type="error" :loading="busy" :disabled="busy" @click="remove">
        {{ busy ? '正在删除…' : '确认删除' }}
      </NButton>
    </footer></AppDialog
  >
  <AIJobsDialog
    v-if="aiImages !== undefined"
    :project-id="project.id"
    :image-ids="aiImages"
    :readonly="project.archived || !managesProject(project)"
    @close="aiImages = undefined"
    @saved="aiSaved"
  />
  <AppDialog v-if="clearing" title="批量清空标注" :busy="busy" @close="clearing = null">
    <div class="dialog-body">
      <template v-if="!clearResult">
        <p>确定清空所选 {{ clearing.images.length }} 张图片的标注？</p>
        <p>将删除这些图片的全部目标框，取消无目标确认，并恢复为未标注。此操作不能撤销。</p>
        <p class="muted">
          图片、项目类别、已有数据集版本和模型保留。标注被其他页面更新的图片会跳过，请刷新后重新检查。
        </p>
        <ul class="image-removal-list">
          <li v-for="item in clearing.images" :key="item.id">{{ item.filename }}</li>
        </ul>
      </template>
      <template v-else>
        <NAlert type="warning" :show-icon="false"
          >已清空 {{ clearResult.cleared_ids.length }} 张，未清空
          {{ clearResult.skipped.length }} 张。</NAlert
        >
        <ul class="image-removal-list">
          <li v-for="item in clearResult.skipped" :key="item.id">
            <strong>{{
              clearing.images.find((image) => image.id === item.id)?.filename || '图片不可用'
            }}</strong>
            <p>{{ item.reason }}</p>
          </li>
        </ul>
      </template>
      <NAlert v-if="actionError" type="error" :show-icon="false" role="alert">{{
        actionError
      }}</NAlert>
    </div>
    <footer class="dialog-footer">
      <NButton :disabled="busy" @click="clearing = null">{{
        clearResult ? '关闭' : '保留标注'
      }}</NButton>
      <NButton
        v-if="!clearResult"
        type="error"
        :loading="busy"
        :disabled="busy"
        @click="clearAnnotations"
        >确认清空标注</NButton
      >
    </footer>
  </AppDialog>
</template>

<style scoped>
.image-grid {
  position: relative;
  user-select: none;
}
.image-grid.is-selecting,
.image-grid.is-selecting :deep(*) {
  cursor: crosshair;
}
.image-marquee {
  position: absolute;
  z-index: 3;
  pointer-events: none;
  border: 1px solid var(--accent);
  background: var(--selection-fill);
}
.image-selection-bar {
  display: flex;
  align-items: center;
  gap: 14px;
  margin-bottom: 14px;
  font-size: 12px;
}
.image-selection-bar > span {
  flex: 1;
}
.image-card {
  position: relative;
}
.image-card.is-selected {
  border-color: var(--accent);
  box-shadow: 0 0 0 1px var(--accent);
}
.image-selection {
  position: absolute;
  z-index: 1;
  top: 8px;
  left: 8px;
  display: flex;
  padding: 5px;
  background: var(--surface);
  border-radius: 4px;
  box-shadow: var(--shadow-panel);
}
.image-removal-list {
  max-height: 260px;
  overflow: auto;
  padding-left: 20px;
  overflow-wrap: anywhere;
}
.image-removal-list li {
  margin: 8px 0;
}
.image-removal-list p {
  margin: 4px 0;
  color: var(--subtle);
}
.annotation-filter {
  width: 132px;
}
</style>
