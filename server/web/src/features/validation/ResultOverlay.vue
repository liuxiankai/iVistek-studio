<script setup lang="ts">
import { computed, watch } from 'vue'
import { useImageViewport } from '../../components/useImageViewport'
import { categoryLabel, imageUrl } from '../projects/api'
import type { EvaluationCategory, ImageResult, ResultBox } from './api'

const props = defineProps<{
  categoryId?: string
  projectId: string
  detail: ImageResult
  categories: EvaluationCategory[]
  showTruth: boolean
  showPredictions: boolean
  problemsOnly: boolean
}>()
const emit = defineEmits<{ error: [] }>()
const view = defineModel<{ zoom: number; x: number; y: number }>('view', {
  default: () => ({ zoom: 1, x: 0, y: 0 }),
})
const colors = { tp: '#16836a', fp: '#db3e47', fn: '#b86a00' }
const boxes = computed(() =>
  [
    ...(props.showTruth
      ? props.detail.truth.map((box) => ({ ...box, layer: 'truth' as const }))
      : []),
    ...(props.showPredictions
      ? props.detail.predictions.map((box) => ({ ...box, layer: 'prediction' as const }))
      : []),
  ].filter(
    (box) =>
      (!props.categoryId || box.category_id === props.categoryId) &&
      (!props.problemsOnly || box.status !== 'tp'),
  ),
)
const fontSize = computed(() => Math.max(props.detail.width, props.detail.height) / 65)
function label(box: ResultBox) {
  const category = props.categories.find((item) => item.id === box.category_id)
  return `${category ? categoryLabel(category) : box.category_id}${box.confidence === null ? '' : ` ${(box.confidence * 100).toFixed(0)}%`}`
}
const { viewport, wheel, pointerDown, pointerMove, stopDrag } = useImageViewport(view)
watch(() => props.detail.image_id, stopDrag)
</script>
<template>
  <div
    ref="viewport"
    class="validation-viewport"
    @wheel.prevent="wheel"
    @pointerdown="pointerDown"
    @pointermove="pointerMove"
    @pointerup="stopDrag"
    @pointercancel="stopDrag"
    @lostpointercapture="stopDrag"
  >
    <svg
      :viewBox="`0 0 ${detail.width} ${detail.height}`"
      :style="{ transform: `translate(${view.x * 100}%, ${view.y * 100}%) scale(${view.zoom})` }"
      role="img"
      aria-label="人工标注与模型预测叠加画面"
    >
      <image
        :href="imageUrl(projectId, detail.image_id, 'original')"
        :width="detail.width"
        :height="detail.height"
        @error="emit('error')"
      />
      <g
        v-for="box in boxes"
        :key="`${box.layer}-${box.id}`"
        :data-layer="box.layer"
        :data-status="box.status"
      >
        <rect
          :x="box.x * detail.width"
          :y="box.y * detail.height"
          :width="box.width * detail.width"
          :height="box.height * detail.height"
          fill="none"
          :stroke="colors[box.status]"
          stroke-width="2"
          :stroke-dasharray="box.layer === 'truth' ? '6 4' : undefined"
          vector-effect="non-scaling-stroke"
        />
        <text
          :x="box.x * detail.width + fontSize / 4"
          :y="
            Math.max(
              fontSize,
              box.y * detail.height + (box.layer === 'truth' ? fontSize : -fontSize / 3),
            )
          "
          :font-size="fontSize"
          font-weight="600"
          :fill="colors[box.status]"
          stroke="white"
          :stroke-width="fontSize / 7"
          paint-order="stroke"
        >
          {{ box.layer === 'truth' ? '标注' : '预测' }} · {{ label(box) }}
        </text>
      </g>
    </svg>
  </div>
</template>
<style scoped>
.validation-viewport {
  height: var(--review-canvas-height);
  overflow: hidden;
  background: var(--surface-variant);
  border: 1px solid var(--border);
  border-radius: 8px;
  cursor: grab;
  touch-action: none;
}
.validation-viewport:active {
  cursor: grabbing;
}
.validation-viewport svg {
  width: 100%;
  height: 100%;
  user-select: none;
}
</style>
