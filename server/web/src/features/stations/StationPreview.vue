<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { NButton } from 'naive-ui'
import { Play, Square } from '@lucide/vue'
import { stateLabels, type Station, type VideoSource } from './api'
import LiveVideo from './LiveVideo.vue'
const props = defineProps<{ station: Station; source: VideoSource }>()
const active = ref(false),
  picture = ref(false),
  frameSize = ref(''),
  displayedFps = ref(0)
const status = computed(() =>
  props.station.statuses.find((item) => item.source_id === props.source.id),
)
const available = computed(
  () =>
    props.station.online &&
    props.station.enabled &&
    props.source.enabled &&
    props.station.config_state === 'applied',
)
function updateFrame(value: { width: number; height: number; fps: number } | null) {
  picture.value = !!value
  frameSize.value = value ? `${value.width} × ${value.height}` : ''
  displayedFps.value = value?.fps ?? 0
}
function start() {
  if (available.value) active.value = true
}
function stop() {
  active.value = false
}
watch(
  [() => props.station.id, () => props.station.revision, () => props.source.id, available],
  stop,
)
</script>
<template>
  <section class="preview-panel">
    <header>
      <div>
        <h3>{{ source.name }}</h3>
        <span
          >{{
            source.kind === 'image'
              ? '图片文件'
              : source.kind === 'file'
                ? '视频文件'
                : 'RTSP 摄像头'
          }}
          · {{ picture ? '实时预览' : (stateLabels[status?.state ?? 'idle'] ?? '等待状态') }}</span
        >
      </div>
      <NButton v-if="active" @click="stop"><Square :size="14" />停止预览</NButton>
      <NButton v-else type="primary" :disabled="!available" @click="start"
        ><Play :size="15" />打开预览</NButton
      >
    </header>
    <LiveVideo
      :key="`${station.id}:${station.revision}:${source.id}`"
      :active="active"
      :url="`/api/stations/${encodeURIComponent(station.id)}/sources/${source.id}/preview/video`"
      :label="`${source.name}实时预览`"
      @frame="updateFrame"
    />
    <footer>
      <span>{{
        picture
          ? `原视频 ${status?.width || '—'} × ${status?.height || '—'} · 预览 ${frameSize || '—'}`
          : '预览不会启动模型检测'
      }}</span>
      <span
        ><template v-if="picture">显示 {{ displayedFps }} 帧/秒 · </template>上限
        {{ source.preview_fps }} 帧/秒</span
      >
    </footer>
  </section>
</template>
<style scoped>
.preview-panel {
  border: 1px solid var(--border);
  border-radius: 10px;
  overflow: hidden;
  background: var(--surface);
}
header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 16px 20px;
}
h3 {
  margin: 0 0 3px;
  font-size: 15px;
}
header span,
footer {
  color: var(--muted);
  font-size: 12px;
}
footer {
  display: flex;
  justify-content: space-between;
  padding: 12px 20px;
}
</style>
