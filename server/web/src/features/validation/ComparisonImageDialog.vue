<script setup lang="ts">
import { onUnmounted, ref, watch } from 'vue'
import { NAlert, NButton, NCheckbox } from 'naive-ui'
import { ArrowLeft, ArrowRight, RotateCcw } from '@lucide/vue'
import AppDialog from '../../components/AppDialog.vue'
import { request, message } from '../../lib/http'
import { projectPath } from '../projects/api'
import ResultOverlay from './ResultOverlay.vue'
import type { Comparison, ImageResult } from './api'
const props = defineProps<{
  projectId: string
  categoryId?: string
  categoryLabel?: string
  thresholdMode?: boolean
  comparison: Comparison
  imageId: string
  previous: boolean
  next: boolean
}>()
const emit = defineEmits<{ close: []; navigate: [offset: number] }>()
const details = ref<ImageResult[]>([]),
  loading = ref(false),
  error = ref(''),
  imageError = ref(false)
const showTruth = ref(true),
  showPredictions = ref(true),
  problemsOnly = ref(false)
const view = ref({ zoom: 1, x: 0, y: 0 })
let controller: AbortController | undefined
watch(
  () => [props.imageId, props.comparison.baseline.id, props.comparison.candidate.id],
  async () => {
    controller?.abort()
    const current = new AbortController()
    controller = current
    loading.value = true
    error.value = ''
    imageError.value = false
    details.value = []
    view.value = { zoom: 1, x: 0, y: 0 }
    try {
      const results = await Promise.all(
        [props.comparison.baseline, props.comparison.candidate].map((run) =>
          request<ImageResult>(
            `${projectPath(props.projectId)}/validations/${run.id}/images/${props.imageId}`,
            { signal: current.signal },
          ),
        ),
      )
      if (!current.signal.aborted) details.value = results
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
  <AppDialog
    :title="thresholdMode ? '同图阈值对比' : '同图模型对比'"
    class="comparison-image-dialog"
    wide
    @close="emit('close')"
  >
    <div class="dialog-body">
      <header class="panel-heading">
        <div>
          <h3>{{ details[0]?.filename ?? '正在加载图片' }}</h3>
          <p v-if="categoryLabel">{{ categoryLabel }}</p>
          <p>左右画面同步缩放和拖动。虚线为标注；红色误检，橙色漏检，绿色正确。</p>
        </div>
        <div class="project-header-actions">
          <NButton
            :disabled="loading || !previous"
            aria-label="上一张对比图片"
            @click="emit('navigate', -1)"
            ><ArrowLeft :size="16" /></NButton
          ><NButton
            :disabled="loading || !next"
            aria-label="下一张对比图片"
            @click="emit('navigate', 1)"
            ><ArrowRight :size="16"
          /></NButton>
        </div>
      </header>
      <div class="comparison-controls">
        <NCheckbox v-model:checked="showTruth">人工标注</NCheckbox
        ><NCheckbox v-model:checked="showPredictions">模型预测</NCheckbox
        ><NCheckbox v-model:checked="problemsOnly">只看问题框</NCheckbox
        ><NButton size="small" @click="view = { zoom: 1, x: 0, y: 0 }"
          ><RotateCcw :size="14" />适应画面</NButton
        ><span>{{ Math.round(view.zoom * 100) }}%</span>
      </div>
      <NAlert v-if="error || imageError" type="error" :show-icon="false" role="alert">{{
        error || '原图加载失败，请检查图片文件。'
      }}</NAlert>
      <NAlert v-if="details.some((item) => item.limit_reached)" type="warning" :show-icon="false"
        >此图片至少一侧达到预测数量上限，预测可能被截断。</NAlert
      >
      <p v-if="loading" class="muted">正在加载两组检测结果…</p>
      <div v-else class="comparison-canvases">
        <section v-for="(detail, index) in details" :key="index">
          <h4>
            {{
              thresholdMode
                ? `阈值 ${(index === 0 ? comparison.baseline : comparison.candidate).options.confidence}`
                : index === 0
                  ? '基准模型'
                  : '当前模型'
            }}
            ·
            {{ (index === 0 ? comparison.baseline : comparison.candidate).context.model_name }}
          </h4>
          <ResultOverlay
            v-model:view="view"
            :project-id="projectId"
            :detail="detail"
            :category-id="categoryId"
            :categories="
              (index === 0 ? comparison.baseline : comparison.candidate).context.categories
            "
            :show-truth="showTruth"
            :show-predictions="showPredictions"
            :problems-only="problemsOnly"
            @error="imageError = true"
          />
        </section>
      </div>
    </div>
  </AppDialog>
</template>
<style scoped>
:global(.app-dialog.comparison-image-dialog) {
  width: min(clamp(1520px, calc(100vw - 400px), 2160px), calc(100vw - 48px));
}
.comparison-controls {
  display: flex;
  gap: 18px;
  align-items: center;
  margin: 16px 0;
}
.comparison-canvases {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 18px;
}
.comparison-canvases h4 {
  margin: 10px 0;
}
</style>
