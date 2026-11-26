<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import { NAlert, NButton, NInput, NProgress } from 'naive-ui'
import { Download, Upload, FileArchive } from '@lucide/vue'
import AppDialog from '../../components/AppDialog.vue'
import { message, request } from '../../lib/http'
import { uploadFile } from '../../lib/upload'
import type { Project } from './api'

interface Transfer {
  id: string
  direction: 'import' | 'export'
  project_id: string
  name: string
  state: 'uploading' | 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled' | 'expired'
  completed: number
  total: number
  error: string
  cancel_requested: number
}
const props = defineProps<{ project?: Project }>()
const emit = defineEmits<{ close: []; changed: [] }>()
const name = ref(''),
  file = ref<File>(),
  busy = ref(false),
  error = ref(''),
  historyError = ref('')
const jobs = ref<Transfer[]>([]),
  uploadProgress = ref(0),
  uploading = ref(false)
const requestId = ref(crypto.randomUUID())
const active = new Set(['uploading', 'queued', 'running'])
const visibleJobs = computed(() =>
  props.project
    ? jobs.value.filter((job) => job.direction === 'export' && job.project_id === props.project!.id)
    : jobs.value,
)
const labels = {
  uploading: '等待上传',
  queued: '等待处理',
  running: '处理中',
  succeeded: '已完成',
  failed: '失败',
  cancelled: '已取消',
  expired: '文件已过期',
}
let disposed = false,
  timer: ReturnType<typeof setTimeout> | undefined
const controller = new AbortController()
let uploadController: AbortController | undefined
let historyGeneration = 0
const seen = new Set<string>()
async function refresh() {
  const generation = ++historyGeneration
  clearTimeout(timer)
  try {
    const values = await request<Transfer[]>('/project-transfers', { signal: controller.signal })
    if (disposed || generation !== historyGeneration) return
    for (const job of values) {
      if (job.state === 'succeeded' && job.direction === 'import' && !seen.has(job.id))
        emit('changed')
      if (job.state === 'succeeded') seen.add(job.id)
    }
    jobs.value = values
    historyError.value = ''
  } catch (cause) {
    if (!disposed && generation === historyGeneration) historyError.value = message(cause)
  } finally {
    if (!disposed && generation === historyGeneration)
      timer = setTimeout(() => void refresh(), 1500)
  }
}
function choose(event: Event) {
  file.value = (event.target as HTMLInputElement).files?.[0]
  if (file.value && !name.value) name.value = file.value.name.replace(/\.zip$/i, '').slice(0, 80)
}
watch([name, file], () => {
  requestId.value = crypto.randomUUID()
  error.value = ''
})
async function start() {
  if (busy.value) return
  if (!props.project && (!file.value || !name.value.trim())) return
  if (file.value && file.value.size > 8 * 1024 ** 3) {
    error.value = '项目包不能超过 8 GB'
    return
  }
  busy.value = true
  error.value = ''
  try {
    const job = await request<Transfer>('/project-transfers', {
      method: 'POST',
      signal: controller.signal,
      body: JSON.stringify({
        request_id: requestId.value,
        direction: props.project ? 'export' : 'import',
        project_id: props.project?.id ?? null,
        name: props.project ? '' : name.value.trim(),
      }),
    })
    if (!props.project && file.value && job.state === 'uploading') {
      uploading.value = true
      uploadProgress.value = 0
      uploadController = new AbortController()
      await uploadFile(
        `/project-transfers/${job.id}/file`,
        file.value,
        uploadController.signal,
        (percentage) => {
          uploadProgress.value = percentage
        },
      )
    }
    requestId.value = crypto.randomUUID()
    await refresh()
  } catch (cause) {
    if (!disposed) error.value = message(cause)
  } finally {
    busy.value = false
    uploading.value = false
  }
}
async function cancel(job: Transfer) {
  try {
    await request(`/project-transfers/${job.id}/cancel`, {
      method: 'POST',
      signal: controller.signal,
    })
    await refresh()
  } catch (cause) {
    if (!disposed) error.value = message(cause)
  }
}
void refresh()
onUnmounted(() => {
  disposed = true
  clearTimeout(timer)
  controller.abort()
  uploadController?.abort()
})
</script>
<template>
  <AppDialog :title="project ? '导出项目' : '导入项目'" :busy="busy" @close="emit('close')">
    <div class="transfer-body">
      <div class="transfer-intro">
        <FileArchive :size="28" :stroke-width="1.5" />
        <div>
          <strong>{{ project?.name || '迁移项目数据' }}</strong>
          <p>类别、原始图片和标注，保留无目标状态与抽帧顺序。</p>
        </div>
      </div>
      <p class="transfer-note">
        不包含模型、训练记录和数据集版本。导入会创建独立的新项目，不覆盖现有数据。
      </p>
      <template v-if="!project">
        <label class="transfer-field"
          >项目文件包<input
            type="file"
            accept=".zip,application/zip"
            :disabled="busy"
            aria-label="项目文件包"
            @change="choose"
        /></label>
        <label class="transfer-field"
          >新项目名称<NInput
            v-model:value="name"
            :maxlength="80"
            :disabled="busy"
            placeholder="输入导入后的项目名称"
            :input-props="{ 'aria-label': '新项目名称' }"
        /></label>
        <p class="transfer-note">请选择本平台导出的 ZIP 项目包，最大 8 GB、20,000 张图片。</p>
      </template>
      <NAlert v-if="error" type="error" :show-icon="false" role="alert">{{ error }}</NAlert>
      <div v-if="uploading" class="transfer-upload" role="status">
        <span>{{
          uploadProgress === 100 ? '上传完成，等待服务端确认…' : `正在上传 ${uploadProgress}%`
        }}</span>
        <NProgress type="line" :percentage="uploadProgress" :show-indicator="false" />
        <NButton size="small" @click="uploadController?.abort()">停止上传</NButton>
      </div>
      <div class="transfer-actions">
        <NButton
          type="primary"
          :loading="busy"
          :disabled="!project && (!file || !name.trim())"
          @click="start"
        >
          <Download v-if="project" :size="16" /><Upload v-else :size="16" />{{
            project ? '生成项目包' : '上传并导入'
          }}
        </NButton>
      </div>
      <div class="transfer-history">
        <h3>最近传输</h3>
        <p class="transfer-note">
          上传完成后可关闭窗口，后台继续处理。导出文件保留 24 小时，可在此下载。
        </p>
        <NAlert v-if="historyError" type="warning" :show-icon="false"
          >{{ historyError }}<NButton size="small" @click="refresh">刷新</NButton></NAlert
        >
        <p v-if="!visibleJobs.length" class="transfer-note">暂无传输任务</p>
        <article v-for="job in visibleJobs" :key="job.id" class="transfer-job">
          <div class="transfer-job-heading">
            <strong>{{ job.name }}</strong
            ><span
              >{{ job.direction === 'import' ? '导入' : '导出' }} · {{ labels[job.state] }}</span
            >
          </div>
          <template v-if="job.state === 'running'">
            <NProgress
              type="line"
              :percentage="job.total ? Math.floor((job.completed / job.total) * 100) : 0"
              :processing="true"
              :show-indicator="false"
            />
            <small
              >{{ job.completed }} / {{ job.total }} 张 ·
              {{
                job.completed === job.total
                  ? '校验清单 / 完成入库'
                  : job.direction === 'import'
                    ? '校验图片与标注'
                    : '写入原图'
              }}</small
            >
          </template>
          <p v-if="job.error" class="transfer-error">{{ job.error }}</p>
          <div class="transfer-job-actions">
            <NButton
              v-if="job.state === 'succeeded' && job.direction === 'export'"
              tag="a"
              :href="`/api/project-transfers/${job.id}/download`"
              size="small"
              >下载项目包</NButton
            >
            <RouterLink
              v-if="job.state === 'succeeded' && job.direction === 'import'"
              :to="`/projects/${job.project_id}/images`"
              @click="emit('close')"
              >打开项目</RouterLink
            >
            <NButton
              v-if="active.has(job.state)"
              size="small"
              :disabled="!!job.cancel_requested || busy"
              @click="cancel(job)"
              >{{ job.cancel_requested ? '正在取消' : '取消任务' }}</NButton
            >
          </div>
        </article>
      </div>
    </div>
  </AppDialog>
</template>
<style scoped>
.transfer-body {
  padding: 0 24px 24px;
  display: grid;
  gap: 16px;
}
.transfer-intro {
  display: flex;
  align-items: center;
  gap: 14px;
}
.transfer-intro > svg {
  color: var(--primary);
  flex-shrink: 0;
}
.transfer-intro p,
.transfer-note {
  color: var(--muted);
  font-size: 12px;
  line-height: 1.7;
  margin: 4px 0 0;
}
.transfer-field {
  display: grid;
  gap: 8px;
  font-size: 13px;
}
.transfer-field input {
  padding: 12px;
  border: 1px dashed var(--border);
  border-radius: 8px;
  background: var(--surface-soft);
}
.transfer-actions,
.transfer-job-actions {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
}
.transfer-history {
  border-top: 1px solid var(--border);
  padding-top: 16px;
  max-height: 360px;
  overflow: auto;
}
.transfer-history h3 {
  margin: 0;
  font-size: 14px;
}
.transfer-job {
  padding: 14px 0;
  display: grid;
  gap: 10px;
  border-bottom: 1px solid var(--border);
}
.transfer-job-heading {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 12px;
}
.transfer-job-heading strong {
  overflow-wrap: anywhere;
}
.transfer-job-heading span,
.transfer-job small {
  font-size: 12px;
  color: var(--muted);
}
.transfer-error {
  color: var(--danger);
  font-size: 12px;
  margin: 0;
}
.transfer-upload {
  display: grid;
  gap: 8px;
  font-size: 13px;
}
</style>
