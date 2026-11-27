<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { NAlert, NButton, NInputNumber, NSwitch, NTag } from 'naive-ui'
import { Download, RefreshCw } from '@lucide/vue'
import AppDialog from '../../components/AppDialog.vue'
import PagePagination from '../../components/PagePagination.vue'
import { request, message } from '../../lib/http'
import { dateLabel, projectPath, type Page, type Project } from '../projects/api'
import { exportStateLabels, terminal, type ModelExport, type ModelVersion } from './api'

const props = defineProps<{ project: Project; model: ModelVersion }>()
const emit = defineEmits<{ close: [] }>()
const base = `${projectPath(props.project.id)}/models/${props.model.id}/exports`
const imageSize = ref<number | null>(props.model.image_size ?? 640)
const dynamic = ref(false),
  busy = ref(false),
  loading = ref(false)
const error = ref(''),
  loadError = ref(''),
  items = ref<ModelExport[]>([])
const page = ref(1),
  pageSize = ref(20),
  total = ref(0)
const controller = new AbortController()
let timer: ReturnType<typeof setTimeout> | undefined
let submission: { request_id: string; image_size: number; dynamic: boolean } | undefined
const valid = computed(
  () =>
    imageSize.value !== null &&
    imageSize.value >= 64 &&
    imageSize.value <= 1280 &&
    imageSize.value % 32 === 0,
)

async function load() {
  if (loading.value || controller.signal.aborted) return
  loading.value = true
  try {
    const result = await request<Page<ModelExport>>(
      `${base}?page=${page.value}&page_size=${pageSize.value}`,
      {
        signal: controller.signal,
      },
    )
    items.value = result.items
    total.value = result.total
    loadError.value = ''
  } catch (cause) {
    if (!controller.signal.aborted) loadError.value = message(cause)
  } finally {
    loading.value = false
  }
}
function schedule() {
  timer = setTimeout(async () => {
    if (!document.hidden) await load()
    if (!controller.signal.aborted) schedule()
  }, 2000)
}
async function submit() {
  if (busy.value || !valid.value || imageSize.value === null) return
  busy.value = true
  error.value = ''
  if (
    !submission ||
    submission.image_size !== imageSize.value ||
    submission.dynamic !== dynamic.value
  ) {
    submission = {
      request_id: crypto.randomUUID(),
      image_size: imageSize.value,
      dynamic: dynamic.value,
    }
  }
  try {
    const job = await request<ModelExport>(base, {
      method: 'POST',
      body: JSON.stringify(submission),
      signal: controller.signal,
    })
    submission = undefined
    page.value = 1
    items.value = [job, ...items.value.filter((item) => item.id !== job.id)].slice(0, 20)
    await load()
  } catch (cause) {
    if (!controller.signal.aborted) error.value = message(cause)
  } finally {
    busy.value = false
  }
}
async function cancel(job: ModelExport) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    const updated = await request<ModelExport>(`${base}/${job.id}/cancel`, {
      method: 'POST',
      signal: controller.signal,
    })
    items.value = items.value.map((item) => (item.id === job.id ? updated : item))
    await load()
  } catch (cause) {
    if (!controller.signal.aborted) error.value = message(cause)
  } finally {
    busy.value = false
  }
}
async function changePage(value: number) {
  page.value = value
  await load()
}
onMounted(async () => {
  await load()
  schedule()
})
onUnmounted(() => {
  controller.abort()
  clearTimeout(timer)
})
</script>

<template>
  <AppDialog title="导出 ONNX" :busy="busy" wide @close="emit('close')">
    <div class="dialog-body onnx-export">
      <div>
        <h3>{{ model.name }}</h3>
        <p class="muted">导出用于外部部署的 ONNX 文件。关闭此窗口后，后台任务仍会继续。</p>
      </div>
      <NAlert type="info" :show-icon="false"
        >使用 FP32、opset
        17，默认单张图片输入。任务与训练共用队列，轮到后开始转换；保留原模型的输出格式。</NAlert
      >
      <div v-if="!project.archived" class="onnx-settings">
        <label class="field"
          ><span>输入尺寸</span>
          <NInputNumber
            v-model:value="imageSize"
            :min="64"
            :max="1280"
            :step="32"
            :disabled="busy"
            :input-props="{ 'aria-label': '输入尺寸' }"
          />
          <small class="muted">正方形边长，需为 32 的倍数；默认沿用训练尺寸。</small>
        </label>
        <div class="field">
          <span>动态输入尺寸</span>
          <NSwitch v-model:value="dynamic" :disabled="busy" aria-label="动态输入尺寸" />
          <small class="muted">开启后支持可变批次和图像尺寸，接入端仍需按模型要求预处理。</small>
        </div>
        <NButton type="primary" :loading="busy" :disabled="!valid || busy" @click="submit"
          >开始导出</NButton
        >
      </div>
      <NAlert v-if="error" type="error" :show-icon="false" role="alert">{{ error }}</NAlert>
      <header class="panel-heading">
        <h3>导出记录</h3>
        <NButton size="small" :loading="loading" @click="load"
          ><RefreshCw :size="14" />刷新记录</NButton
        >
      </header>
      <NAlert v-if="loadError" type="warning" :show-icon="false" role="alert">{{
        loadError
      }}</NAlert>
      <p v-if="!items.length && !loading" class="muted">暂无导出记录。完成后可在这里下载文件。</p>
      <article v-for="job in items" :key="job.id" class="onnx-record">
        <div class="onnx-record-heading">
          <div>
            <NTag
              size="small"
              :bordered="false"
              :type="
                job.state === 'succeeded' ? 'success' : job.state === 'failed' ? 'error' : 'default'
              "
              >{{
                job.cancel_requested && !terminal.has(job.state)
                  ? '等待取消确认'
                  : exportStateLabels[job.state]
              }}</NTag
            >
            <span
              >{{ job.options.image_size }} × {{ job.options.image_size }} ·
              {{ job.options.dynamic ? '动态输入' : '固定输入' }}</span
            >
          </div>
          <NButton v-if="job.state === 'succeeded'" tag="a" :href="`/api${base}/${job.id}/download`"
            ><Download :size="14" />下载 ONNX</NButton
          >
          <NButton
            v-else-if="!terminal.has(job.state)"
            :disabled="busy || job.cancel_requested"
            @click="cancel(job)"
            >取消导出</NButton
          >
        </div>
        <p class="muted">
          {{ dateLabel(job.created_at)
          }}<template v-if="job.size_bytes">
            · {{ (job.size_bytes / 1024 ** 2).toFixed(1) }} MB</template
          >
        </p>
        <p v-if="job.state === 'queued'" class="muted">等待前面的训练或导出任务完成。</p>
        <NAlert v-if="job.error" type="warning" :show-icon="false">{{ job.error }}</NAlert>
        <details v-if="job.log_tail" class="training-log">
          <summary>转换日志</summary>
          <pre>{{ job.log_tail }}</pre>
        </details>
      </article>
      <PagePagination
        v-if="total"
        :page="page"
        :total="total"
        :page-size="pageSize"
        :busy="loading || busy"
        @change="changePage"
        @size-change="
          ($event) => {
            pageSize = $event
            changePage(1)
          }
        "
      />
    </div>
    <footer class="dialog-footer">
      <NButton :disabled="busy" @click="emit('close')">关闭</NButton>
    </footer>
  </AppDialog>
</template>

<style scoped>
.onnx-export {
  display: grid;
  gap: 16px;
}
.onnx-export h3,
.onnx-export p {
  margin: 0;
}
.onnx-settings {
  display: grid;
  grid-template-columns: 1fr 1fr auto;
  gap: 20px;
  align-items: center;
}
.onnx-settings .field {
  display: grid;
  gap: 6px;
  align-content: start;
}
.onnx-settings .n-switch {
  justify-self: start;
}
.onnx-record {
  display: grid;
  gap: 10px;
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 14px;
}
.onnx-record-heading,
.onnx-record-heading > div {
  display: flex;
  gap: 12px;
  align-items: center;
}
.onnx-record-heading {
  justify-content: space-between;
}
</style>
