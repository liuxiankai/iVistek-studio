<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import { NAlert, NButton } from 'naive-ui'
import { ImagePlus, Video } from '@lucide/vue'
import type { AssemblyPart } from './brakeValve'

const props = defineProps<{
  parts: AssemblyPart[]
  selected: string
  stationId: string
  sourceId: string
  disabled?: boolean
}>()
const emit = defineEmits<{ box: [id: string, box: [number, number, number, number]] }>()
const image = ref(''),
  error = ref(''),
  busy = ref(false),
  file = ref<HTMLInputElement>()
const drawing = ref<[number, number, number, number] | null>(null)
const current = computed(() => props.parts.find((part) => part.id === props.selected))
let start: [number, number] | null = null,
  controller: AbortController | undefined,
  timer: ReturnType<typeof setTimeout> | undefined
let activePointer: number | null = null,
  disposed = false,
  generation = 0
function clear() {
  generation++
  controller?.abort()
  clearTimeout(timer)
  busy.value = false
  if (image.value) URL.revokeObjectURL(image.value)
  image.value = ''
  start = null
  drawing.value = null
}
async function show(blob: Blob, version: number) {
  if (blob.size > 12 * 1024 * 1024) throw new Error('参考图请控制在 12 MB 内。')
  const bitmap = await createImageBitmap(blob)
  try {
    if (bitmap.width > 12000 || bitmap.height > 12000) throw new Error('参考图尺寸过大。')
  } finally {
    bitmap.close()
  }
  if (disposed || version !== generation) return
  if (image.value) URL.revokeObjectURL(image.value)
  image.value = URL.createObjectURL(blob)
}
async function upload(event: Event) {
  const input = event.target as HTMLInputElement
  const selected = input.files?.[0]
  input.value = ''
  if (!selected) return
  clear()
  error.value = ''
  busy.value = true
  const version = generation
  try {
    await show(selected, version)
  } catch {
    if (!disposed && version === generation)
      error.value = '无法读取参考图，请使用不超过 12 MB 的有效图片。'
  } finally {
    if (!disposed && version === generation) busy.value = false
  }
}
function capture() {
  clear()
  error.value = ''
  busy.value = true
  const currentController = new AbortController()
  const version = generation
  controller = currentController
  const deadline = Date.now() + 12000
  async function next() {
    try {
      const response = await fetch(
        `/api/stations/${encodeURIComponent(props.stationId)}/sources/${encodeURIComponent(props.sourceId)}/preview`,
        {
          signal: AbortSignal.any([currentController.signal, AbortSignal.timeout(4000)]),
          cache: 'no-store',
        },
      )
      if (currentController.signal.aborted || disposed) return
      if (response.status === 204 && Date.now() < deadline) {
        timer = setTimeout(() => void next(), 500)
        return
      }
      if (!response.ok || response.status === 204)
        throw new Error('未获取到工位画面，请先在工位管理确认视频源可用。')
      await show(await response.blob(), version)
      if (!disposed && version === generation) busy.value = false
    } catch (cause) {
      if (!currentController.signal.aborted && !disposed) {
        error.value = cause instanceof Error ? cause.message : '获取画面失败'
        busy.value = false
      }
    }
  }
  void next()
}
function point(event: PointerEvent): [number, number] {
  const bounds = (event.currentTarget as SVGSVGElement).getBoundingClientRect()
  return [
    Math.min(1, Math.max(0, (event.clientX - bounds.left) / bounds.width)),
    Math.min(1, Math.max(0, (event.clientY - bounds.top) / bounds.height)),
  ]
}
function down(event: PointerEvent) {
  if (!current.value || props.disabled || event.button !== 0) return
  activePointer = event.pointerId
  start = point(event)
  drawing.value = [start[0], start[1], 0, 0]
  ;(event.currentTarget as SVGSVGElement).setPointerCapture(event.pointerId)
}
function move(event: PointerEvent) {
  if (!start || event.pointerId !== activePointer) return
  const end = point(event)
  drawing.value = [
    Math.min(start[0], end[0]),
    Math.min(start[1], end[1]),
    Math.abs(start[0] - end[0]),
    Math.abs(start[1] - end[1]),
  ]
}
function finish(event: PointerEvent) {
  if (event.pointerId !== activePointer || props.disabled) {
    cancel()
    return
  }
  move(event)
  if (drawing.value && drawing.value[2] > 0.005 && drawing.value[3] > 0.005)
    emit('box', props.selected, drawing.value)
  start = null
  drawing.value = null
  activePointer = null
}
function cancel() {
  start = null
  drawing.value = null
  activePointer = null
}
watch(() => [props.stationId, props.sourceId], clear)
watch(() => props.selected, cancel)
onUnmounted(() => {
  disposed = true
  clear()
})
</script>
<template>
  <div class="position-editor">
    <div class="position-actions">
      <NButton
        size="small"
        :loading="busy"
        :disabled="disabled || busy || !stationId || !sourceId"
        @click="capture"
        ><Video :size="14" />获取工位画面</NButton
      >
      <NButton size="small" :disabled="disabled || busy" @click="file?.click()"
        ><ImagePlus :size="14" />选择参考图</NButton
      >
      <input
        ref="file"
        type="file"
        accept="image/jpeg,image/png,image/webp"
        aria-label="安装位置参考图"
        hidden
        @change="upload"
      />
    </div>
    <NAlert v-if="error" type="error" :show-icon="false">{{ error }}</NAlert>
    <div v-if="image" class="canvas">
      <img :src="image" alt="安装位置参考画面" draggable="false" />
      <svg
        viewBox="0 0 1 1"
        preserveAspectRatio="none"
        aria-label="绘制零件安装位置"
        @pointerdown="down"
        @pointermove="move"
        @pointerup="finish"
        @pointercancel="cancel"
      >
        <rect
          v-for="part in parts"
          :key="part.id"
          :x="part.box[0]"
          :y="part.box[1]"
          :width="part.box[2]"
          :height="part.box[3]"
          :class="{ selected: part.id === selected }"
        >
          <title>{{ part.name }}</title>
        </rect>
        <rect
          v-if="drawing"
          :x="drawing[0]"
          :y="drawing[1]"
          :width="drawing[2]"
          :height="drawing[3]"
          class="drawing"
        />
      </svg>
    </div>
    <p>
      {{
        current
          ? `当前标定：${current.name || '未命名零件'}。拖动画出零件安装完成时的目标框。`
          : '先选择一个零件，再标定它安装完成时的位置。'
      }}参考图仅在本页使用，不上传或保存；相机移动后需重新标定。
    </p>
  </div>
</template>
<style scoped>
.position-editor {
  display: grid;
  gap: 12px;
}
.position-actions {
  display: flex;
  gap: 8px;
}
.canvas {
  position: relative;
  width: 100%;
  background: var(--media-bg);
  border-radius: 6px;
  overflow: hidden;
  line-height: 0;
}
img {
  width: 100%;
  max-height: none;
  display: block;
}
svg {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  touch-action: none;
  cursor: crosshair;
}
rect {
  fill: var(--selection-fill);
  stroke: var(--border-strong);
  stroke-width: 1.5;
  vector-effect: non-scaling-stroke;
}
rect.selected {
  stroke: var(--accent);
  fill: var(--selection-fill);
  stroke-width: 2;
}
rect.drawing {
  stroke: #e89b27;
  fill: #e89b2718;
}
p {
  margin: 0;
  font-size: 11px;
  line-height: 1.7;
  color: var(--muted);
}
</style>
