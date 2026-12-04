<script setup lang="ts">
import { ref, watch } from 'vue'
import { NButton } from 'naive-ui'
import { ChevronLeft, ChevronRight, Info, Pencil, Scan, Trash2, ZoomIn, ZoomOut } from '@lucide/vue'
import { useImageViewport } from '../../components/useImageViewport'
import { managesProject } from '../accounts/session'
import AppDialog from '../../components/AppDialog.vue'
import ImageReferences from './ImageReferences.vue'
import { imageUrl, type DataImage, type Project } from './api'
import { byteLabel } from './importProgress'
import { request } from '../../lib/http'
import { annotationPath, type AnnotationDocument, type Box } from '../annotations/api'
const props = defineProps<{
  project: Project
  image: DataImage
  position: number
  total: number
  busy: boolean
}>()
const emit = defineEmits<{ close: []; remove: []; step: [offset: number] }>()
const view = ref({ zoom: 1, x: 0, y: 0 })
const { viewport, wheel, pointerDown, pointerMove, stopDrag, setZoom } = useImageViewport(view)
const info = ref(false),
  showBoxes = ref(true),
  boxes = ref<Box[]>([]),
  boxError = ref(false),
  failed = ref(false)
watch(
  () => props.image,
  async (item, _, cleanup) => {
    setZoom(1)
    stopDrag()
    boxes.value = []
    boxError.value = false
    failed.value = false
    if (item.annotation_state !== 'completed') return
    const controller = new AbortController()
    cleanup(() => controller.abort())
    try {
      const doc = await request<AnnotationDocument>(annotationPath(props.project.id, item.id), {
        signal: controller.signal,
      })
      if (!controller.signal.aborted) boxes.value = doc.objects
    } catch {
      if (!controller.signal.aborted) boxError.value = true
    }
  },
  { immediate: true },
)
function step(offset: number) {
  if (!props.busy && props.position + offset >= 1 && props.position + offset <= props.total)
    emit('step', offset)
}
function shortcut(event: KeyboardEvent) {
  if (
    event.altKey ||
    event.ctrlKey ||
    event.metaKey ||
    event.shiftKey ||
    (event.target instanceof Element &&
      event.target.closest('input,textarea,[role=combobox],select'))
  )
    return
  if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
    event.preventDefault()
    step(event.key === 'ArrowLeft' ? -1 : 1)
  }
}
</script>
<template>
  <AppDialog
    :title="image.filename"
    class="photo-viewer"
    wide
    @close="emit('close')"
    @keydown="shortcut"
  >
    <div class="photo-body">
      <div
        ref="viewport"
        class="photo-stage"
        @wheel.prevent="wheel"
        @pointerdown="pointerDown"
        @pointermove="pointerMove"
        @pointerup="stopDrag"
        @pointercancel="stopDrag"
        @lostpointercapture="stopDrag"
      >
        <div
          class="photo-content"
          :style="{
            transform: `translate(${view.x * 100}%, ${view.y * 100}%) scale(${view.zoom})`,
          }"
        >
          <img
            v-if="!failed"
            :key="image.id"
            draggable="false"
            :src="imageUrl(project.id, image.id, 'original')"
            :alt="image.filename"
            @error="failed = true"
          />
          <span v-else role="alert">原图加载失败。</span>
          <svg
            v-if="!failed && showBoxes && boxes.length"
            aria-label="已保存的标注框"
            :viewBox="`0 0 ${image.width} ${image.height}`"
          >
            <rect
              v-for="box in boxes"
              :key="box.id"
              :x="box.x * image.width"
              :y="box.y * image.height"
              :width="box.width * image.width"
              :height="box.height * image.height"
              vector-effect="non-scaling-stroke"
            />
          </svg>
        </div>
        <span v-if="boxError" role="alert" class="photo-note">标注框加载失败</span>
      </div>
      <aside v-if="info" class="photo-info" aria-label="图片信息">
        <h3>图片信息</h3>
        <dl>
          <dt>尺寸</dt>
          <dd>{{ image.width }} × {{ image.height }} 像素</dd>
          <dt>大小</dt>
          <dd>{{ byteLabel(image.size_bytes) }}</dd>
          <template v-if="image.source_video"
            ><dt>来源视频</dt>
            <dd>{{ image.source_video }}</dd></template
          >
          <template v-if="image.timestamp_seconds != null"
            ><dt>帧时间</dt>
            <dd>{{ image.timestamp_seconds.toFixed(3) }} 秒</dd></template
          >
        </dl>
        <ImageReferences
          :key="image.id"
          :project-id="project.id"
          :image-id="image.id"
          compact
          @navigate="emit('close')"
        />
        <NButton
          v-if="!project.archived && managesProject(project)"
          quaternary
          type="error"
          @click="emit('remove')"
          ><Trash2 :size="14" />删除图片</NButton
        >
      </aside>
    </div>
    <footer class="photo-tools">
      <div class="photo-zoom">
        <NButton
          quaternary
          circle
          aria-label="缩小预览"
          :disabled="view.zoom <= 1"
          @click="setZoom(view.zoom / 1.5)"
          ><ZoomOut :size="16"
        /></NButton>
        <NButton quaternary aria-label="适应画面" title="适应画面" @click="setZoom(1)"
          >{{ Math.round(view.zoom * 100) }}%</NButton
        >
        <NButton
          quaternary
          circle
          aria-label="放大预览"
          :disabled="view.zoom >= 8"
          @click="setZoom(view.zoom * 1.5)"
          ><ZoomIn :size="16"
        /></NButton>
      </div>
      <div class="photo-paging">
        <NButton
          quaternary
          circle
          aria-label="上一张图片"
          :disabled="busy || position <= 1"
          @click="step(-1)"
          ><ChevronLeft :size="18" /></NButton
        ><span>{{ position }} / {{ total }}</span
        ><NButton
          quaternary
          circle
          aria-label="下一张图片"
          :disabled="busy || position >= total"
          @click="step(1)"
          ><ChevronRight :size="18"
        /></NButton>
      </div>
      <NButton
        v-if="image.annotation_state === 'completed'"
        quaternary
        :aria-pressed="showBoxes"
        @click="showBoxes = !showBoxes"
        ><Scan :size="15" />标注框</NButton
      >
      <NButton quaternary :aria-expanded="info" @click="info = !info"
        ><Info :size="15" />图片信息</NButton
      >
      <RouterLink
        v-slot="{ href, navigate }"
        custom
        :to="{ path: `/projects/${project.id}/annotate`, query: { image: image.id } }"
        ><NButton tag="a" type="primary" :href="href" @click="navigate"
          ><Pencil :size="14" />{{
            project.archived || project.access_role === 'viewer' ? '查看标注' : '标注这张图片'
          }}</NButton
        ></RouterLink
      >
    </footer>
  </AppDialog>
</template>
<style scoped>
:global(.app-dialog.photo-viewer) {
  width: min(1480px, 94vw);
}
:global(.photo-viewer .n-card-header__main) {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.photo-body {
  display: flex;
  height: min(72dvh, 900px);
}
.photo-stage {
  position: relative;
  flex: 1;
  min-width: 0;
  display: grid;
  place-items: center;
  overflow: hidden;
  touch-action: none;
  user-select: none;
  background: var(--media-bg);
  color: white;
}
.photo-content {
  position: absolute;
  inset: 0;
  display: grid;
  place-items: center;
}
.photo-stage img,
.photo-stage svg {
  position: absolute;
  width: 100%;
  height: 100%;
  object-fit: contain;
}
.photo-stage svg {
  fill: none;
  stroke: #55e6b3;
  stroke-width: 2;
  pointer-events: none;
}
.photo-note {
  position: absolute;
  bottom: 10px;
  background: #252a32;
  padding: 3px 8px;
}
.photo-info {
  width: 330px;
  overflow: auto;
  padding: 20px;
  border-left: 1px solid var(--border);
  overflow-wrap: anywhere;
}
.photo-info h3,
.photo-info :deep(h3) {
  font-size: 14px;
  margin: 0 0 12px;
}
.photo-info dl {
  display: grid;
  grid-template-columns: auto 1fr;
  gap: 8px 16px;
  margin: 0 0 20px;
}
.photo-info dt {
  color: var(--muted);
}
.photo-info dd {
  margin: 0;
}
.photo-info section {
  padding: 18px 0;
  border-top: 1px solid var(--border);
}
.photo-zoom,
.photo-tools,
.photo-paging {
  display: flex;
  align-items: center;
  gap: 10px;
}
.photo-tools {
  padding: 10px 18px;
  border-top: 1px solid var(--border);
}
.photo-paging {
  margin-inline: auto;
  font-variant-numeric: tabular-nums;
}
</style>
