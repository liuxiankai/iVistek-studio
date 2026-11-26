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
const showTruth = ref(true),
  showPredictions = ref(true),
  problemsOnly = ref(false)
const view = ref({ zoom: 1, x: 0, y: 0 })
const addingReview = ref(false),
  reviewMessage = ref('')
let controller: AbortController | undefined
const labels = { tp: '正确', fp: '误检', fn: '漏检' }
const boxes = computed(() =>
  [
    ...(showTruth.value
      ? (detail.value?.truth ?? []).map((box) => ({ ...box, layer: 'truth' as const }))
      : []),
    ...(showPredictions.value
      ? (detail.value?.predictions ?? []).map((box) => ({ ...box, layer: 'prediction' as const }))
      : []),
  ].filter((box) => !problemsOnly.value || box.status !== 'tp'),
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
          <p>虚线：人工标注 · 实线：模型预测 · 红色：误检 · 橙色：漏检 · 绿色：正确</p>
        </div>
        <div class="project-header-actions">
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
      <div
        v-if="
          editable &&
          run.state === 'succeeded' &&
          detail &&
          (detail.predictions.some((b) => b.status === 'fp') ||
            detail.truth.some((b) => b.status === 'fn'))
        "
        class="review-actions"
      >
        <NButton size="small" @click="addingReview = true">将此图加入复核</NButton
        ><span v-if="reviewMessage">{{ reviewMessage }}</span
        ><RouterLink
          v-if="reviewMessage"
          :to="{
            path: `/projects/${projectId}/annotate`,
            query: { review: run.id, image: imageId },
          }"
          >打开标注复核</RouterLink
        >
      </div>
      <div class="validation-controls">
        <NCheckbox v-model:checked="showTruth">人工标注</NCheckbox
        ><NCheckbox v-model:checked="showPredictions">模型预测</NCheckbox
        ><NCheckbox v-model:checked="problemsOnly">只看问题框</NCheckbox
        ><NButton size="small" @click="reset"><RotateCcw :size="14" />适应画面</NButton
        ><span class="muted">滚轮缩放，拖动查看 · {{ Math.round(view.zoom * 100) }}%</span>
      </div>
      <div v-if="loading" class="loading-state">正在加载检测结果…</div>
      <div v-else-if="detail" class="validation-image-layout">
        <ResultOverlay
          v-model:view="view"
          :project-id="projectId"
          :detail="detail"
          :categories="run.context.categories"
          :show-truth="showTruth"
          :show-predictions="showPredictions"
          :problems-only="problemsOnly"
          @error="imageError = true"
        />
        <aside class="validation-box-list">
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
    @close="addingReview = false"
    @added="reviewAdded"
  />
</template>

<style scoped>
:global(.app-dialog.validation-dialog) {
  width: min(clamp(1200px, calc(100vw - 720px), 1840px), calc(100vw - 48px));
}
.validation-controls {
  display: flex;
  align-items: center;
  gap: 18px;
  margin: 14px 0;
}
.validation-image-layout {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 220px;
  gap: 16px;
}
.review-actions {
  display: flex;
  gap: 12px;
  align-items: center;
  margin-top: 12px;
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
