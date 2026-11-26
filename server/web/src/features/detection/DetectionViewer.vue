<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ScanLine } from '@lucide/vue'
import type { DetectionCategory, DetectionResult } from './api'
import { overlays, type ImageOverlay } from './plugins/image-inspection'
const props = withDefaults(
  defineProps<{
    result: DetectionResult | null
    categories: DetectionCategory[]
    active: boolean
    error: string
    historical?: boolean
    interactive?: boolean
    showBoxes?: boolean
  }>(),
  { showBoxes: true },
)
const zoom = defineModel<number>('zoom', { default: 1 })
const viewport = ref<HTMLElement>(),
  offset = ref({ x: 0, y: 0 })
let drag: { x: number; y: number; originX: number; originY: number } | null = null
function constrain() {
  const width = viewport.value?.clientWidth ?? 0,
    height = viewport.value?.clientHeight ?? 0
  offset.value = {
    x: Math.max(
      (-width * (zoom.value - 1)) / 2,
      Math.min((width * (zoom.value - 1)) / 2, offset.value.x),
    ),
    y: Math.max(
      (-height * (zoom.value - 1)) / 2,
      Math.min((height * (zoom.value - 1)) / 2, offset.value.y),
    ),
  }
}
function wheel(event: WheelEvent) {
  if (!props.interactive) return
  event.preventDefault()
  const box = viewport.value?.getBoundingClientRect()
  if (!box) return
  const next = Math.max(1, Math.min(8, zoom.value * (event.deltaY < 0 ? 1.15 : 1 / 1.15)))
  const ratio = next / zoom.value
  offset.value = {
    x: (event.clientX - box.left - box.width / 2) * (1 - ratio) + offset.value.x * ratio,
    y: (event.clientY - box.top - box.height / 2) * (1 - ratio) + offset.value.y * ratio,
  }
  zoom.value = next
  constrain()
}
function pointerDown(event: PointerEvent) {
  if (!props.interactive || event.button !== 0 || zoom.value <= 1) return
  drag = { x: event.clientX, y: event.clientY, originX: offset.value.x, originY: offset.value.y }
  ;(event.currentTarget as HTMLElement).setPointerCapture(event.pointerId)
}
function pointerMove(event: PointerEvent) {
  if (!drag) return
  offset.value = {
    x: drag.originX + event.clientX - drag.x,
    y: drag.originY + event.clientY - drag.y,
  }
  constrain()
}
watch(zoom, constrain)
watch(
  () => [props.result?.session_id, props.result?.sequence],
  () => {
    zoom.value = 1
    offset.value = { x: 0, y: 0 }
    drag = null
  },
)
const fontSize = computed(() =>
  props.result ? Math.max(props.result.width, props.result.height) / 55 : 18,
)
const regions = computed(() => (props.showBoxes ? overlays(props.result?.overlays) : []))
function polygon(region: ImageOverlay): string {
  const value = props.result
  return value
    ? region.points.map((p) => `${p.x * value.width},${p.y * value.height}`).join(' ')
    : ''
}
function category(id: string) {
  return props.categories.find((item) => item.id === id)
}
</script>
<template>
  <div
    ref="viewport"
    class="detection-viewer"
    :class="{ interactive }"
    @wheel="wheel"
    @pointerdown="pointerDown"
    @pointermove="pointerMove"
    @pointerup="drag = null"
    @pointercancel="drag = null"
    @lostpointercapture="drag = null"
  >
    <svg
      v-if="result?.jpeg_base64"
      :viewBox="`0 0 ${result.width} ${result.height}`"
      :style="
        interactive
          ? { transform: `translate(${offset.x}px, ${offset.y}px) scale(${zoom})` }
          : undefined
      "
      role="img"
      :aria-label="historical ? '历史检测关键画面' : '实时检测结果画面'"
    >
      <image
        :href="`data:image/jpeg;base64,${result.jpeg_base64}`"
        :width="result.width"
        :height="result.height"
      />
      <g
        v-for="(box, index) in showBoxes === false ? [] : result.detections"
        :key="index"
        data-detection-box
      >
        <rect
          :x="box.x * result.width"
          :y="box.y * result.height"
          :width="box.width * result.width"
          :height="box.height * result.height"
          fill="none"
          :stroke="category(box.category_id)?.color ?? '#5ba0ff'"
          stroke-width="2"
          vector-effect="non-scaling-stroke"
        />
        <text
          :x="box.x * result.width + 3"
          :y="Math.max(fontSize, box.y * result.height - 5)"
          :font-size="fontSize"
          :fill="category(box.category_id)?.color ?? '#5ba0ff'"
          stroke="#172130"
          :stroke-width="fontSize / 8"
          paint-order="stroke"
          font-weight="600"
        >
          {{ category(box.category_id)?.description || category(box.category_id)?.name }}
          {{ (box.confidence * 100).toFixed(0) }}%
        </text>
      </g>
      <polygon
        v-for="(region, index) in regions"
        :key="`region-${index}`"
        :points="polygon(region)"
        fill="none"
        :stroke="
          region.role === 'issue' ? '#ef4444' : region.role === 'target' ? '#22c55e' : '#60a5fa'
        "
        :stroke-dasharray="region.role === 'reference' ? '6 4' : undefined"
        stroke-width="2"
        vector-effect="non-scaling-stroke"
        data-inspection-overlay
      >
        <title>{{ region.label }}</title>
      </polygon>
    </svg>
    <div v-else class="viewer-placeholder">
      <ScanLine :size="42" :stroke-width="1.2" /><strong>{{
        historical ? '未保存关键画面' : active ? '等待新的检测结果' : '检测画面'
      }}</strong
      ><span>{{
        error ||
        (historical
          ? '此记录只保留结构化结果，无法补回当时画面。'
          : active
            ? '准备检测或等待工位画面。过期结果不会作为实时画面显示。'
            : '选择应用和方案并启动检测，查看画面与检查结果。')
      }}</span>
    </div>
  </div>
</template>
<style scoped>
.detection-viewer {
  display: flex;
  width: 100%;
  min-width: 0;
  align-items: center;
  justify-content: center;
  background: var(--media-bg);
  border-radius: 8px;
  aspect-ratio: 16/9;
  max-height: 530px;
  overflow: hidden;
}
.detection-viewer > svg {
  width: 100%;
  height: 100%;
}
.detection-viewer.interactive {
  touch-action: none;
  user-select: none;
  cursor: grab;
}
.detection-viewer.interactive:active {
  cursor: grabbing;
}
.viewer-placeholder {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 14px;
  color: var(--media-muted);
  padding: 24px;
  text-align: center;
}
.viewer-placeholder strong {
  font-size: 16px;
  color: var(--media-text);
  font-weight: 500;
}
.viewer-placeholder span {
  font-size: 12px;
}
</style>
