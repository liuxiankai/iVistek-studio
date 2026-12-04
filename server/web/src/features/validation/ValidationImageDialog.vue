<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import { NAlert, NButton, NCheckbox, NTag } from 'naive-ui'
import { ArrowLeft, ArrowRight, RotateCcw } from '@lucide/vue'
import AppDialog from '../../components/AppDialog.vue'
import { request, message } from '../../lib/http'
import { categoryLabel, projectPath } from '../projects/api'
import type { ImageResult, ResultBox, ValidationRun } from './api'
import ResultOverlay from './ResultOverlay.vue'
import ReviewAddDialog from './ReviewAddDialog.vue'

const props = defineProps<{
  projectId: string
  categoryId?: string | null
  kind?: string
  editable?: boolean
  run: ValidationRun
  imageId: string
  previous: boolean
  next: boolean
}>()
const emit = defineEmits<{ close: []; navigate: [offset: number] }>()
const detail = ref<ImageResult | null>(null),
  error = ref(''),
  loading = ref(false),
  imageError = ref(false)
const categoryOnly = ref(true)
const sourceCategory = computed(() =>
  props.run.context.categories.find((c) => c.id === props.categoryId),
)
const visibleCategory = computed(() => (categoryOnly.value ? sourceCategory.value?.id : undefined))
const issueStatus = computed(() =>
  props.kind === 'false_positive' ? 'fp' : props.kind === 'false_negative' ? 'fn' : undefined,
)
const showTruth = ref(true),
  showPredictions = ref(true),
  problemsOnly = ref(!!props.categoryId && !!issueStatus.value)
const displayDetail = computed(() => {
  const image = detail.value
  if (!image || !problemsOnly.value || !issueStatus.value || !props.categoryId) return image
  return {
    ...image,
    truth: image.truth.filter((box) => box.status === issueStatus.value),
    predictions: image.predictions.filter((box) => box.status === issueStatus.value),
  }
})
const reviewable = computed(() => {
  const matches = (box: ResultBox) =>
    (!props.categoryId || box.category_id === props.categoryId) &&
    (issueStatus.value ? box.status === issueStatus.value : box.status !== 'tp')
  return detail.value?.predictions.some(matches) || detail.value?.truth.some(matches)
})
const view = ref({ zoom: 1, x: 0, y: 0 })
const showDetails = ref(false)
const addingReview = ref(false),
  reviewMessage = ref('')
let controller: AbortController | undefined
const labels = { tp: '正确', fp: '误检', fn: '漏检' }
const boxes = computed(() =>
  [
    ...(showTruth.value
      ? (displayDetail.value?.truth ?? []).map((box) => ({ ...box, layer: 'truth' as const }))
      : []),
    ...(showPredictions.value
      ? (displayDetail.value?.predictions ?? []).map((box) => ({
          ...box,
          layer: 'prediction' as const,
        }))
      : []),
  ].filter(
    (box) =>
      (!visibleCategory.value || box.category_id === visibleCategory.value) &&
      (!problemsOnly.value || box.status !== 'tp'),
  ),
)
function label(box: ResultBox) {
  const category = props.run.context.categories.find((item) => item.id === box.category_id)
  return `${category ? categoryLabel(category) : box.category_id}${box.confidence === null ? '' : ` ${(box.confidence * 100).toFixed(0)}%`}`
}
function reset() {
  view.value = { zoom: 1, x: 0, y: 0 }
}
function reviewAdded() {
  addingReview.value = false
  reviewMessage.value = '已加入复核列表'
}
watch(
  () => props.imageId,
  async (id) => {
    controller?.abort()
    const current = new AbortController()
    controller = current
    detail.value = null
    error.value = ''
    loading.value = true
    imageError.value = false
    reviewMessage.value = ''
    reset()
    try {
      const result = await request<ImageResult>(
        `${projectPath(props.projectId)}/validations/${props.run.id}/images/${id}`,
        { signal: current.signal },
      )
      if (!current.signal.aborted) detail.value = result
    } catch (cause) {
      if (!current.signal.aborted) error.value = message(cause)
    } finally {
      if (!current.signal.aborted) loading.value = false
    }
  },
  { immediate: true },
)
onUnmounted(() => controller?.abort())
</script>

<template>
  <AppDialog title="检测结果对照" class="validation-dialog" wide @close="emit('close')">
    <div class="dialog-body validation-viewer">
      <header class="panel-heading">
        <div>
          <h3>{{ detail?.filename ?? '正在加载图片' }}</h3>
          <p>
            {{ run.context.model_name }} · {{ run.context.dataset_name }}
            <template v-if="detail">
              · 全图误检 {{ detail.predictions.filter((box) => box.status === 'fp').length }} · 漏检
              {{ detail.truth.filter((box) => box.status === 'fn').length }}</template
            >
          </p>
        </div>
        <div class="project-header-actions">
          <div v-if="editable && run.state === 'succeeded' && reviewable" class="review-actions">
            <NButton size="small" @click="addingReview = true">将此图加入复核</NButton
            ><span v-if="reviewMessage">{{ reviewMessage }}</span
            ><RouterLink
              v-if="reviewMessage"
              :to="{
                path: `/projects/${projectId}/annotate`,
                query: { review: run.id, image: imageId, sourceCategory: categoryId },
              }"
              >打开标注复核</RouterLink
            >
          </div>
          <NButton
            :disabled="!previous || loading"
            aria-label="上一张"
            @click="emit('navigate', -1)"
            ><ArrowLeft :size="16" /></NButton
          ><NButton :disabled="!next || loading" aria-label="下一张" @click="emit('navigate', 1)"
            ><ArrowRight :size="16"
          /></NButton>
        </div>
      </header>
      <NAlert v-if="error || imageError" type="error" :show-icon="false" role="alert">{{
        error || '图片加载失败，请检查原图文件。'
      }}</NAlert>
      <NAlert v-if="detail?.limit_reached" type="warning" :show-icon="false"
        >此图片达到 1000 个预测框上限，可能有预测被截断。</NAlert
      >
      <div class="validation-controls">
        <NCheckbox v-if="sourceCategory" v-model:checked="categoryOnly"
          >只看 {{ categoryLabel(sourceCategory) }}</NCheckbox
        >
        <NCheckbox v-model:checked="showTruth" aria-label="人工标注"
          ><i aria-hidden="true" class="layer-line truth"></i>人工标注</NCheckbox
        ><NCheckbox v-model:checked="showPredictions" aria-label="模型预测"
          ><i aria-hidden="true" class="layer-line"></i>模型预测</NCheckbox
        ><NCheckbox v-model:checked="problemsOnly">{{
          categoryId && issueStatus ? '只看' + labels[issueStatus] + '框' : '只看问题框'
        }}</NCheckbox
        ><NButton size="small" @click="reset"><RotateCcw :size="14" />适应画面</NButton
        ><span class="muted">滚轮缩放，拖动查看 · {{ Math.round(view.zoom * 100) }}%</span>
        <NButton
          class="box-toggle"
          size="small"
          :aria-expanded="showDetails"
          @click="showDetails = !showDetails"
          >框明细</NButton
        >
      </div>
      <div v-if="loading" class="loading-state">正在加载检测结果…</div>
      <div
        v-else-if="displayDetail"
        class="validation-image-layout"
        :class="{ expanded: showDetails }"
      >
        <ResultOverlay
          v-model:view="view"
          :project-id="projectId"
          :detail="displayDetail"
          :category-id="visibleCategory"
          :categories="run.context.categories"
          :show-truth="showTruth"
          :show-predictions="showPredictions"
          :problems-only="problemsOnly"
          @error="imageError = true"
        />
        <aside v-if="showDetails" class="validation-box-list">
          <h4>当前显示 {{ boxes.length }} 个框</h4>
          <p v-if="!boxes.length" class="muted">当前条件下没有目标框。</p>
          <div v-for="box in boxes" :key="`${box.layer}-${box.id}`" class="validation-box-row">
            <NTag
              size="small"
              :bordered="false"
              :type="box.status === 'fp' ? 'error' : box.status === 'fn' ? 'warning' : 'success'"
              >{{ labels[box.status] }}</NTag
            >
            <div>
              <strong>{{ label(box) }}</strong
              ><small>{{ box.layer === 'truth' ? '人工标注' : '模型预测' }}</small>
            </div>
          </div>
        </aside>
      </div>
    </div>
  </AppDialog>
  <ReviewAddDialog
    v-if="addingReview"
    :project-id="projectId"
    :run-id="run.id"
    :image-id="imageId"
    :kind="kind"
    :category="categoryId"
    :category-label="sourceCategory && categoryLabel(sourceCategory)"
    @close="addingReview = false"
    @added="reviewAdded"
  />
</template>

<style scoped>
:global(.app-dialog.validation-dialog) {
  width: min(1540px, 94vw);
}
.validation-controls {
  display: flex;
  align-items: center;
  gap: 18px;
  margin: 14px 0;
}
.layer-line {
  display: inline-block;
  width: 14px;
  margin: 0 5px 3px 0;
  border-top: 2px solid currentColor;
}
.layer-line.truth {
  border-top-style: dashed;
}
.box-toggle {
  margin-left: auto;
}
.validation-image-layout :deep(.validation-viewport) {
  height: clamp(360px, 58dvh, 780px);
}
.validation-image-layout.expanded {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 220px;
  gap: 16px;
}
.review-actions {
  display: flex;
  gap: 12px;
  align-items: center;
}
.validation-box-list {
  max-height: var(--review-canvas-height);
  overflow: auto;
}
.validation-box-list h4 {
  margin: 0 0 12px;
}
.validation-box-row {
  display: flex;
  gap: 8px;
  padding: 9px 0;
  border-bottom: 1px solid var(--border);
}
.validation-box-row strong {
  display: block;
  font-size: 12px;
  overflow-wrap: anywhere;
}
.validation-box-row small {
  color: var(--muted);
}
</style>
