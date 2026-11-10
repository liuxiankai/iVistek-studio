<script setup lang="ts">
import { computed, onUnmounted, ref } from 'vue'
import {
  NAlert,
  NButton,
  NInput,
  NInputNumber,
  NUpload,
  NUploadDragger,
  type UploadFileInfo,
  useMessage,
} from 'naive-ui'
import { Film, UploadCloud, X } from '@lucide/vue'
import { message, request } from '../../lib/http'
import { uploadFile } from '../../lib/upload'
import { projectPath, type ImportBatch } from './api'
import ImportProgress from './ImportProgress.vue'
import { byteLabel } from './importProgress'

const props = defineProps<{ projectId: string }>()
const emit = defineEmits<{ changed: []; busy: [value: boolean]; activeBatch: [id: string] }>()
const notices = useMessage()
const file = ref<File | null>(null)
const files = ref<UploadFileInfo[]>([])
const name = ref(''),
  source = ref(''),
  error = ref('')
const interval = ref<number | null>(1),
  start = ref<number | null>(0),
  end = ref<number | null>(null)
const duration = ref<number | null>(null),
  percentage = ref(0),
  busy = ref(false)
const phase = ref<'preparing' | 'uploading' | 'submitting'>('preparing')
const transferred = ref(0)
let controller: AbortController | undefined
let disposed = false
const effectiveEnd = computed(() =>
  end.value === null
    ? duration.value
    : duration.value === null
      ? end.value
      : Math.min(end.value, duration.value),
)
const estimate = computed(() =>
  effectiveEnd.value !== null && start.value !== null && interval.value
    ? Math.max(0, Math.ceil((effectiveEnd.value - start.value) / interval.value))
    : null,
)
const validation = computed(() => {
  if (interval.value === null || interval.value < 0.1 || interval.value > 3600)
    return '抽帧间隔需在 0.1～3600 秒之间。'
  if (start.value === null || start.value < 0 || start.value >= 7200)
    return '开始时间需在 0～7200 秒之间。'
  if (effectiveEnd.value !== null && effectiveEnd.value <= start.value)
    return '结束时间必须晚于开始时间，且开始时间不能超出视频时长。'
  if ((end.value ?? effectiveEnd.value ?? 0) > 7200)
    return '请设置结束时间，最多处理视频前 2 小时。'
  if (estimate.value !== null && estimate.value > 5000)
    return '预计超过 5000 张，请增大间隔或缩短时间范围。'
  return ''
})
function choose(values: UploadFileInfo[]) {
  if (busy.value) return
  const chosen = values.at(-1)?.file
  if (!chosen) return
  if (chosen.size > 2 * 1024 ** 3) {
    error.value = '单个视频不能超过 2 GB。'
    return
  }
  if (source.value) URL.revokeObjectURL(source.value)
  file.value = chosen
  files.value = values.slice(-1)
  source.value = URL.createObjectURL(chosen)
  duration.value = null
  error.value = ''
  name.value = `${chosen.name.replace(/\.[^.]+$/, '')} 抽帧`.slice(0, 100)
}
function metadata(event: Event) {
  const value = (event.target as HTMLVideoElement).duration
  duration.value = Number.isFinite(value) && value > 0 ? value : null
}
async function submit() {
  if (!file.value || busy.value || validation.value || !name.value.trim()) return
  busy.value = true
  emit('busy', true)
  percentage.value = 0
  transferred.value = 0
  phase.value = 'preparing'
  error.value = ''
  controller = new AbortController()
  const signal = controller.signal
  let batchId = ''
  const base = `${projectPath(props.projectId)}/imports`
  try {
    const batch = await request<ImportBatch>(base, {
      method: 'POST',
      body: JSON.stringify({
        name: name.value.trim(),
        video: {
          interval_seconds: interval.value,
          start_seconds: start.value,
          end_seconds: end.value,
        },
      }),
    })
    batchId = batch.id
    emit('activeBatch', batchId)
    if (disposed || signal.aborted) throw new DOMException('上传已停止', 'AbortError')
    phase.value = 'uploading'
    await uploadFile(
      `${base}/${batchId}/video?filename=${encodeURIComponent(file.value.name)}`,
      file.value,
      signal,
      (value, loaded) => {
        percentage.value = value
        transferred.value = Math.min(loaded, file.value?.size ?? loaded)
      },
    )
    if (disposed || signal.aborted) throw new DOMException('上传已停止', 'AbortError')
    phase.value = 'submitting'
    await request(`${base}/${batchId}/submit`, { method: 'POST' })
    if (signal.aborted) throw new DOMException('上传已停止', 'AbortError')
    if (!disposed) {
      notices.success('视频已上传，正在后台抽帧')
      file.value = null
      files.value = []
      URL.revokeObjectURL(source.value)
      source.value = ''
      duration.value = null
    }
  } catch (cause) {
    if (signal.aborted || disposed) {
      if (batchId && !disposed) {
        try {
          await request(`${base}/${batchId}/cancel`, { method: 'POST' })
        } catch (cancelError) {
          error.value = `${message(cancelError)} 请在导入记录中取消批次。`
        }
      }
    } else
      error.value = `${message(cause)}${batchId ? ' 已接收的视频可在导入记录中继续处理；未完成上传请取消批次后重试。' : ''}`
  } finally {
    if (!disposed) {
      busy.value = false
      emit('busy', false)
      emit('activeBatch', '')
      emit('changed')
    }
  }
}
onUnmounted(() => {
  disposed = true
  controller?.abort()
  if (source.value) URL.revokeObjectURL(source.value)
})
</script>
<template>
  <section class="import-box video-import-box" :class="{ 'has-file': file }">
    <NAlert v-if="error" type="error" class="feedback" :show-icon="false" role="alert">{{
      error
    }}</NAlert>
    <ImportProgress
      v-if="busy"
      :steps="['上传视频', '视频抽帧', '图片入库']"
      :step="0"
      :title="
        phase === 'preparing'
          ? '正在创建导入任务'
          : phase === 'submitting'
            ? '上传完成，正在提交任务'
            : percentage === 100
              ? '文件已发送，等待服务端确认'
              : '正在上传视频'
      "
      :percentage="phase === 'uploading' ? percentage : null"
      :detail="`${byteLabel(transferred)} / ${byteLabel(file?.size ?? 0)} · 上传期间请保持当前页面打开`"
    />
    <NUpload
      :file-list="files"
      :default-upload="false"
      :show-file-list="false"
      accept=".mp4,.mov,.mkv,.webm,.avi"
      :input-props="{ 'aria-label': '选择导入视频' }"
      :disabled="busy"
      @update:file-list="choose"
    >
      <NUploadDragger
        class="upload-target video-upload-target"
        :class="{ 'file-selected': file }"
        role="button"
        :tabindex="busy ? -1 : 0"
        :aria-disabled="busy"
        aria-label="选择或拖放视频"
        @keydown.enter.prevent="($event.currentTarget as HTMLElement).click()"
        @keydown.space.prevent="($event.currentTarget as HTMLElement).click()"
      >
        <Film :size="28" :stroke-width="1.5" /><strong>{{
          file ? file.name : '拖放视频到这里，或点击选择'
        }}</strong>
        <span>{{
          file
            ? `${byteLabel(file.size)} · 点击更换视频`
            : 'MP4 / MOV / MKV / WebM / AVI · 每批一个视频 · 最大 2 GB'
        }}</span>
      </NUploadDragger>
    </NUpload>
    <div v-if="file" class="video-import-content">
      <div class="video-source-preview">
        <div class="import-section-title">
          <Film :size="15" />视频预览<span v-if="duration !== null"
            >{{ duration.toFixed(1) }} 秒</span
          >
        </div>
        <video :key="source" :src="source" controls preload="metadata" @loadedmetadata="metadata" />
        <p class="muted">预览用于确认素材；如浏览器无法播放，仍可提交给后台解码。</p>
      </div>
      <form class="video-import-form" @submit.prevent="submit">
        <div class="import-section-title">抽帧设置<span>按固定时间间隔提取图片</span></div>
        <div class="field-stack">
          <label for="video-batch-name">批次名称</label
          ><NInput
            v-model:value="name"
            :input-props="{ id: 'video-batch-name' }"
            :maxlength="100"
            :disabled="busy"
          />
        </div>
        <div class="video-options">
          <div class="field-stack">
            <label for="frame-interval">抽帧间隔（秒）</label
            ><NInputNumber
              v-model:value="interval"
              :min="0.1"
              :max="3600"
              :step="0.1"
              :input-props="{ id: 'frame-interval' }"
              :disabled="busy"
            />
          </div>
          <div class="field-stack">
            <label for="video-start">开始时间（秒）</label
            ><NInputNumber
              v-model:value="start"
              :min="0"
              :max="7199.9"
              :input-props="{ id: 'video-start' }"
              :disabled="busy"
            />
          </div>
          <div class="field-stack">
            <label for="video-end">结束时间（秒）</label
            ><NInputNumber
              v-model:value="end"
              :min="0.1"
              :max="7200"
              placeholder="视频结尾"
              clearable
              :input-props="{ id: 'video-end' }"
              :disabled="busy"
            />
          </div>
        </div>
        <div class="extraction-estimate">
          <strong>{{
            estimate !== null ? `预计最多 ${estimate.toLocaleString()} 张` : '上传后确认抽帧数量'
          }}</strong
          ><span>每隔 {{ interval ?? '—' }} 秒一张 · 结束时间不包含在内</span>
        </div>
        <NAlert v-if="validation" type="warning" :show-icon="false" role="alert">{{
          validation
        }}</NAlert>
        <div class="import-submit-row">
          <NButton
            v-if="!busy"
            type="primary"
            attr-type="submit"
            :disabled="!!validation || !name.trim()"
            ><UploadCloud :size="16" />上传并抽帧</NButton
          ><NButton v-else @click="controller?.abort()"><X :size="16" />停止上传</NButton>
          <span>每批最多 5000 张，相同内容自动跳过</span>
        </div>
      </form>
    </div>
  </section>
</template>
