<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { NButton } from 'naive-ui'
import { ZoomIn, ZoomOut, Scan, MousePointer2, SquareDashedMousePointer, Hand } from '@lucide/vue'
import { categoryLabel, type Category } from '../projects/api'
import type { Box } from './api'
import DrawCategoryPicker from './DrawCategoryPicker.vue'

const props = withDefaults(
  defineProps<{
    src: string
    width: number
    height: number
    boxes: Box[]
    categories: Pick<Category, 'id' | 'name' | 'description' | 'color'>[]
    category: string
    selected: string
    readonly: boolean
    contextBoxes?: Box[]
    candidateStyle?: boolean
    allowDraw?: boolean
  }>(),
  { allowDraw: true, contextBoxes: () => [] },
)
const emit = defineEmits<{
  change: [boxes: Box[]]
  select: [id: string]
  interaction: [active: boolean]
  category: [id: string]
}>()
const host = ref<HTMLElement>(),
  svg = ref<SVGSVGElement>()
const size = ref({ width: 1, height: 1 }),
  zoom = ref(1),
  pan = ref({ x: 0, y: 0 })
const ready = ref(false),
  failed = ref(false),
  tool = ref<'select' | 'draw' | 'pan'>(props.allowDraw === false ? 'select' : 'draw')
const space = ref(false),
  preview = ref<Box[] | null>(null)
const display = computed(() => preview.value ?? props.boxes)
const scale = computed(
  () =>
    Math.min((size.value.width - 40) / props.width, (size.value.height - 40) / props.height) *
    zoom.value,
)
const ox = computed(() => (size.value.width - props.width * scale.value) / 2 + pan.value.x)
const oy = computed(() => (size.value.height - props.height * scale.value) / 2 + pan.value.y)
const corners = ['nw', 'n', 'ne', 'e', 'se', 's', 'sw', 'w'] as const
const picker = ref<{ id: string; x: number; y: number } | null>(null)
function closePicker() {
  picker.value = null
}
function chooseCategory(id: string) {
  if (
    !props.readonly &&
    picker.value?.id === props.selected &&
    props.boxes.some((box) => box.id === picker.value?.id)
  )
    emit('category', id)
  closePicker()
  svg.value?.focus({ preventScroll: true })
}
type Corner = (typeof corners)[number]
type Gesture = {
  type: 'draw' | 'move' | 'resize' | 'pan'
  id: number
  start: { x: number; y: number }
  boxes: Box[]
  target: string
  corner?: Corner
  pan: { x: number; y: number }
}
let gesture: Gesture | null = null
let observer: ResizeObserver | undefined
const color = (id: string) => props.categories.find((c) => c.id === id)?.color ?? '#3468db'
const label = (id: string) => {
  const category = props.categories.find((c) => c.id === id)
  return category ? categoryLabel(category) : '未知类别'
}
const clamp = (n: number, min = 0, max = 1) => Math.max(min, Math.min(max, n))
function point(event: PointerEvent | WheelEvent) {
  const rect = svg.value!.getBoundingClientRect()
  return {
    x: (event.clientX - rect.left - ox.value) / scale.value / props.width,
    y: (event.clientY - rect.top - oy.value) / scale.value / props.height,
  }
}
function begin(event: PointerEvent, target = '', corner?: Corner) {
  closePicker()
  if (!ready.value || gesture || ![0, 1].includes(event.button)) return
  const isPan = space.value || tool.value === 'pan' || event.button === 1
  const type = isPan
    ? 'pan'
    : corner
      ? 'resize'
      : tool.value === 'draw'
        ? 'draw'
        : target
          ? 'move'
          : null
  if (!type || (!isPan && props.readonly)) {
    emit('select', target)
    return
  }
  if (type === 'draw' && (!props.category || props.allowDraw === false)) return
  const start = point(event)
  if (!isPan && (start.x < 0 || start.y < 0 || start.x > 1 || start.y > 1)) return
  event.preventDefault()
  svg.value?.focus()
  svg.value?.setPointerCapture(event.pointerId)
  gesture = {
    type,
    id: event.pointerId,
    start,
    target,
    corner,
    boxes: props.boxes.map((box) => ({ ...box })),
    pan: { x: event.clientX, y: event.clientY },
  }
  emit('interaction', true)
  if (type === 'draw') {
    const box: Box = {
      id: crypto.randomUUID().replaceAll('-', ''),
      category_id: props.category,
      kind: 'bbox',
      x: start.x,
      y: start.y,
      width: 0,
      height: 0,
    }
    gesture.target = box.id
    gesture.boxes.push(box)
  }
  if (!isPan) {
    preview.value = gesture.boxes.map((box) => ({ ...box }))
    emit('select', gesture.target)
  }
}
function move(event: PointerEvent) {
  if (!gesture || gesture.id !== event.pointerId) return
  if (gesture.type === 'pan') {
    pan.value = {
      x: pan.value.x + event.clientX - gesture.pan.x,
      y: pan.value.y + event.clientY - gesture.pan.y,
    }
    gesture.pan = { x: event.clientX, y: event.clientY }
    return
  }
  const current = point(event)
  const original = gesture.boxes.find((box) => box.id === gesture!.target)!
  const box = { ...original }
  if (gesture.type === 'draw') {
    box.x = Math.min(gesture.start.x, clamp(current.x))
    box.y = Math.min(gesture.start.y, clamp(current.y))
    box.width = Math.abs(clamp(current.x) - gesture.start.x)
    box.height = Math.abs(clamp(current.y) - gesture.start.y)
  } else if (gesture.type === 'move') {
    box.x = clamp(original.x + current.x - gesture.start.x, 0, 1 - box.width)
    box.y = clamp(original.y + current.y - gesture.start.y, 0, 1 - box.height)
  } else {
    const right = original.x + original.width,
      bottom = original.y + original.height
    const minW = 1 / props.width,
      minH = 1 / props.height
    if (gesture.corner!.includes('w')) {
      box.x = clamp(current.x, 0, right - minW)
      box.width = right - box.x
    } else if (gesture.corner!.includes('e'))
      box.width = clamp(current.x, original.x + minW, 1) - original.x
    if (gesture.corner!.includes('n')) {
      box.y = clamp(current.y, 0, bottom - minH)
      box.height = bottom - box.y
    } else if (gesture.corner!.includes('s'))
      box.height = clamp(current.y, original.y + minH, 1) - original.y
  }
  preview.value = gesture.boxes.map((item) => (item.id === box.id ? box : { ...item }))
}
function finish(event?: PointerEvent, cancel = false) {
  if (!gesture) return
  if (event && event.pointerId !== gesture.id) return
  const current = gesture
  gesture = null
  if (svg.value?.hasPointerCapture(current.id)) svg.value.releasePointerCapture(current.id)
  if (!cancel && current.type !== 'pan' && preview.value) {
    const result = preview.value.filter(
      (box) => box.width * props.width >= 1 && box.height * props.height >= 1,
    )
    if (JSON.stringify(result) !== JSON.stringify(props.boxes)) emit('change', result)
    if (current.type === 'draw' && event && result.some((box) => box.id === current.target)) {
      const anchor = { id: current.target, x: event.clientX, y: event.clientY }
      void nextTick(() => {
        if (
          !props.readonly &&
          props.selected === anchor.id &&
          props.boxes.some((box) => box.id === anchor.id)
        )
          picker.value = anchor
      })
    }
  }
  preview.value = null
  emit('interaction', false)
}
function fit() {
  if (gesture) return
  zoom.value = 1
  pan.value = { x: 0, y: 0 }
}
function magnify(factor: number) {
  if (!gesture) zoom.value = clamp(zoom.value * factor, 0.25, 12)
}
function wheel(event: WheelEvent) {
  closePicker()
  if (gesture) return
  const before = point(event)
  const oldScale = scale.value
  zoom.value = clamp(zoom.value * Math.exp(-event.deltaY * 0.001), 0.25, 12)
  pan.value = {
    x: pan.value.x + (before.x - 0.5) * props.width * (oldScale - scale.value),
    y: pan.value.y + (before.y - 0.5) * props.height * (oldScale - scale.value),
  }
}
function key(event: KeyboardEvent) {
  if (
    (event.target as HTMLElement)?.closest(
      'input,textarea,select,[contenteditable="true"],[role="dialog"]',
    )
  )
    return
  if (event.code === 'Space') {
    event.preventDefault()
    space.value = event.type === 'keydown'
  }
  if (event.type !== 'keydown' || event.ctrlKey || event.metaKey || event.altKey) return
  if (event.key.toLowerCase() === 'v') tool.value = 'select'
  if (event.key.toLowerCase() === 'b' && props.allowDraw !== false) tool.value = 'draw'
  if (event.key.toLowerCase() === 'h') tool.value = 'pan'
  if (event.key === 'Escape') finish(undefined, true)
}
function blur() {
  closePicker()
  space.value = false
  finish(undefined, true)
}
watch(
  () => props.src,
  () => {
    closePicker()
    ready.value = false
    failed.value = false
    finish(undefined, true)
    fit()
  },
)
watch(
  () => [props.readonly, props.selected, props.boxes.some((box) => box.id === picker.value?.id)],
  () => {
    if (
      props.readonly ||
      props.selected !== picker.value?.id ||
      !props.boxes.some((box) => box.id === picker.value?.id)
    )
      closePicker()
  },
)
onMounted(() => {
  observer = new ResizeObserver((entries) => {
    const rect = entries[0]!.contentRect
    size.value = { width: rect.width, height: rect.height }
  })
  observer.observe(host.value!)
  window.addEventListener('keydown', key)
  window.addEventListener('keyup', key)
  window.addEventListener('blur', blur)
})
onUnmounted(() => {
  observer?.disconnect()
  window.removeEventListener('keydown', key)
  window.removeEventListener('keyup', key)
  window.removeEventListener('blur', blur)
})
defineExpose({ fit })
</script>
<template>
  <div class="annotation-canvas-shell">
    <div class="canvas-tools">
      <div class="canvas-tool-group" role="group" aria-label="画布工具">
        <NButton
          size="small"
          :type="tool === 'select' ? 'primary' : 'default'"
          :secondary="tool === 'select'"
          title="选择 / 移动（V）"
          aria-label="选择工具"
          @click="tool = 'select'"
          ><MousePointer2 :size="16" /><span class="canvas-tool-label">选择</span></NButton
        >
        <NButton
          size="small"
          :type="tool === 'draw' ? 'primary' : 'default'"
          :secondary="tool === 'draw'"
          :disabled="readonly || !category || allowDraw === false"
          title="矩形标注（B）"
          aria-label="画框工具"
          @click="tool = 'draw'"
          ><SquareDashedMousePointer :size="16" /><span class="canvas-tool-label"
            >画框</span
          ></NButton
        >
        <NButton
          size="small"
          :type="tool === 'pan' ? 'primary' : 'default'"
          :secondary="tool === 'pan'"
          title="平移（H / 按住空格）"
          aria-label="平移工具"
          @click="tool = 'pan'"
          ><Hand :size="16" /><span class="canvas-tool-label">平移</span></NButton
        >
      </div>
      <span class="canvas-tools-spacer" /><NButton
        size="small"
        aria-label="缩小画面"
        @click="magnify(0.8)"
        ><ZoomOut :size="15" /></NButton
      ><span class="canvas-zoom-value">{{ Math.round(zoom * 100) }}%</span
      ><NButton size="small" aria-label="放大画面" @click="magnify(1.25)"
        ><ZoomIn :size="15" /></NButton
      ><NButton size="small" aria-label="适应画布" @click="fit"><Scan :size="15" /></NButton>
    </div>
    <div
      ref="host"
      class="annotation-canvas"
      :class="{ 'is-drawing': tool === 'draw' && !readonly, 'is-panning': tool === 'pan' || space }"
    >
      <svg
        ref="svg"
        tabindex="0"
        role="img"
        aria-label="标注画布"
        :viewBox="`0 0 ${size.width} ${size.height}`"
        @pointerdown="begin($event)"
        @pointermove="move"
        @pointerup="finish($event)"
        @pointercancel="finish($event, true)"
        @lostpointercapture="finish($event, true)"
        @wheel.prevent="wheel"
        @contextmenu.prevent
      >
        <g :transform="`translate(${ox} ${oy}) scale(${scale})`">
          <image
            :key="src"
            :href="src"
            :width="width"
            :height="height"
            @load="ready = true"
            @error="failed = true"
          />
          <template v-if="ready">
            <g v-for="box in contextBoxes ?? []" :key="`context-${box.id}`" pointer-events="none">
              <rect
                :x="box.x * width"
                :y="box.y * height"
                :width="box.width * width"
                :height="box.height * height"
                fill="none"
                stroke="#94a3b8"
                stroke-width="1.5"
                vector-effect="non-scaling-stroke"
              />
              <text
                :x="box.x * width"
                :y="Math.max(14 / scale, box.y * height - 5 / scale)"
                :font-size="12 / scale"
                fill="#64748b"
                stroke="white"
                :stroke-width="3 / scale"
                paint-order="stroke"
              >
                {{ label(box.category_id) }} · 已有
              </text>
            </g>
            <g
              v-for="box in display"
              :key="box.id"
              :data-box-id="box.id"
              @pointerdown.stop="begin($event, box.id)"
            >
              <rect
                :x="box.x * width"
                :y="box.y * height"
                :width="box.width * width"
                :height="box.height * height"
                :fill="color(box.category_id)"
                :fill-opacity="box.id === selected ? 0.15 : 0.05"
                :stroke="color(box.category_id)"
                :stroke-dasharray="candidateStyle ? '6 3' : undefined"
                :stroke-width="box.id === selected ? 2.5 : 1.5"
                vector-effect="non-scaling-stroke"
              />
              <text
                :x="box.x * width + 3 / scale"
                :y="Math.max(14 / scale, box.y * height - 5 / scale)"
                :font-size="12 / scale"
                :fill="color(box.category_id)"
                stroke="white"
                :stroke-width="3 / scale"
                paint-order="stroke"
                pointer-events="none"
              >
                {{ label(box.category_id) }}
              </text>
              <template v-if="box.id === selected && !readonly">
                <rect
                  v-for="corner in corners"
                  :key="corner"
                  :data-handle="corner"
                  :x="
                    (box.x +
                      (corner.includes('e')
                        ? box.width
                        : corner.includes('w')
                          ? 0
                          : box.width / 2)) *
                      width -
                    4 / scale
                  "
                  :y="
                    (box.y +
                      (corner.includes('s')
                        ? box.height
                        : corner.includes('n')
                          ? 0
                          : box.height / 2)) *
                      height -
                    4 / scale
                  "
                  :width="8 / scale"
                  :height="8 / scale"
                  fill="white"
                  :stroke="color(box.category_id)"
                  :stroke-width="1 / scale"
                  :style="{
                    cursor:
                      corner === 'n' || corner === 's'
                        ? 'ns-resize'
                        : corner === 'e' || corner === 'w'
                          ? 'ew-resize'
                          : corner === 'nw' || corner === 'se'
                            ? 'nwse-resize'
                            : 'nesw-resize',
                  }"
                  @pointerdown.stop="begin($event, box.id, corner)"
                />
              </template>
            </g>
          </template>
        </g>
      </svg>
      <div v-if="!ready" class="canvas-message">
        {{ failed ? '原图加载失败，请检查连接后重新打开。' : '正在加载原图…' }}
      </div>
    </div>
    <DrawCategoryPicker
      v-if="picker"
      :key="picker.id"
      :x="picker.x"
      :y="picker.y"
      :categories="categories"
      :selected="boxes.find((box) => box.id === picker?.id)?.category_id ?? category"
      @choose="chooseCategory"
      @close="closePicker"
    />
    <div class="canvas-caption">
      <span>{{ width }} × {{ height }} px</span
      ><span>{{
        readonly
          ? '滚轮缩放 · 空格平移'
          : allowDraw
            ? 'B 画框 · V 选择 · 滚轮缩放 · 空格平移'
            : 'V 选择 · 滚轮缩放 · 空格平移'
      }}</span>
    </div>
  </div>
</template>
