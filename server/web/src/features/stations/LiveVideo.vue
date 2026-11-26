<script setup lang="ts">
import { onUnmounted, ref, watch } from 'vue'
import { Video } from '@lucide/vue'
import { playPreviewVideo } from './previewVideo'
import { message } from '../../lib/http'

const props = defineProps<{ url: string; label: string; active: boolean }>()
const emit = defineEmits<{
  frame: [value: { width: number; height: number; fps: number } | null]
}>()
const video = ref<HTMLVideoElement>()
const picture = ref(false),
  error = ref('')
let controller: AbortController | undefined
let retry: ReturnType<typeof setTimeout> | undefined
let watchdog: ReturnType<typeof setInterval> | undefined
let generation = 0,
  callback = 0

function reset() {
  generation++
  controller?.abort()
  clearTimeout(retry)
  clearInterval(watchdog)
  video.value?.cancelVideoFrameCallback(callback)
  video.value?.pause()
  picture.value = false
  emit('frame', null)
}
async function connect(run: number) {
  const player = video.value
  if (!player || !props.active || document.hidden || run !== generation) return
  const current = new AbortController()
  controller = current
  let lastFrame = performance.now()
  let times: number[] = []
  const observe = (now: number) => {
    if (run !== generation || current.signal.aborted) return
    lastFrame = performance.now()
    picture.value = true
    error.value = ''
    times.push(now)
    times = times.filter((time) => time >= now - 2000)
    emit('frame', {
      width: player.videoWidth,
      height: player.videoHeight,
      fps: times.length > 1 ? Math.round(((times.length - 1) * 1000) / (now - times[0]!)) : 0,
    })
    callback = player.requestVideoFrameCallback(observe)
  }
  callback = player.requestVideoFrameCallback(observe)
  watchdog = setInterval(() => {
    if (performance.now() - lastFrame > (picture.value ? 3000 : 12000)) {
      error.value = '视频画面中断，正在重新连接。'
      current.abort()
    }
  }, 250)
  try {
    await playPreviewVideo(player, props.url, current.signal)
  } catch (cause) {
    if (run === generation && !current.signal.aborted) error.value = message(cause)
  } finally {
    if (run === generation) {
      clearInterval(watchdog)
      player.cancelVideoFrameCallback(callback)
      picture.value = false
      emit('frame', null)
      if (props.active && !document.hidden) retry = setTimeout(() => void connect(run), 1500)
    }
  }
}
function restart() {
  reset()
  error.value = ''
  void connect(generation)
}
watch([() => props.url, () => props.active, video], restart, { flush: 'post' })
document.addEventListener('visibilitychange', restart)
onUnmounted(() => {
  reset()
  document.removeEventListener('visibilitychange', restart)
})
</script>
<template>
  <div class="preview-screen">
    <video
      v-show="picture"
      ref="video"
      muted
      playsinline
      :role="picture ? 'img' : undefined"
      :aria-label="label"
    />
    <div v-if="!picture" class="preview-placeholder">
      <Video :size="38" :stroke-width="1.2" />
      <strong>{{ active ? '等待视频画面' : '按需查看现场画面' }}</strong>
      <span>{{
        error ||
        (active ? '正在连接视频源，首次打开可能需要几秒钟。' : '点击打开预览，开始连接所选视频源。')
      }}</span>
    </div>
  </div>
</template>
<style scoped>
.preview-screen {
  background: var(--media-bg);
  width: 100%;
  min-width: 0;
  aspect-ratio: 16/9;
  max-height: var(--preview-max-height);
  display: flex;
  align-items: center;
  justify-content: center;
  overflow: hidden;
}
video {
  width: 100%;
  height: 100%;
  object-fit: contain;
}
.preview-placeholder {
  display: flex;
  align-items: center;
  flex-direction: column;
  gap: 12px;
  color: var(--media-muted);
  padding: 24px;
  text-align: center;
}
.preview-placeholder strong {
  font-size: 15px;
  color: var(--media-text);
  font-weight: 500;
}
.preview-placeholder span {
  font-size: 13px;
}
</style>
