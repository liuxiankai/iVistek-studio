<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { NAlert, NButton } from 'naive-ui'
import { Database, HardDrive, RefreshCw } from '@lucide/vue'
import { request, message } from '../../lib/http'
import type { DatasetVersion } from '../datasets/api'
import {
  bytes,
  identity,
  type StorageOverview,
  type StorageResource,
} from '../system/useTrainingCleanup'

const props = defineProps<{ projectId: string; taskId: string; datasetId: string }>()
const version = ref<DatasetVersion>(),
  storage = ref<StorageOverview>()
const versionError = ref(''),
  storageError = ref(''),
  busy = ref(false)
let controller: AbortController | undefined
const resources = computed(() => [
  ...new Map((storage.value?.items ?? []).map((item) => [identity(item), item])).values(),
])
const shared = computed(() =>
  resources.value.filter((item) => ['package', 'blob'].includes(item.kind)),
)
const independent = computed(() =>
  resources.value.filter((item) => item.tasks.some((task) => task.id === props.taskId)),
)
const copies = computed(() => independent.value.filter((item) => item.kind === 'dataset'))
const results = computed(() =>
  independent.value.filter((item) => ['outputs', 'records'].includes(item.kind)),
)
function amount(items: StorageResource[], remoteRequired = false) {
  if (!storage.value || !items.length || items.every((item) => item.bytes === null)) return '未知'
  const total = items.reduce((sum, item) => sum + (item.bytes ?? 0), 0)
  const incomplete =
    items.some((item) => !item.complete || item.bytes === null) ||
    (remoteRequired && storage.value.trainer_state !== 'available')
  return `${bytes(total)}${incomplete ? '（部分统计）' : ''}`
}
async function load() {
  controller?.abort()
  const active = new AbortController()
  controller = active
  busy.value = true
  version.value = undefined
  storage.value = undefined
  versionError.value = ''
  storageError.value = ''
  await Promise.all([
    request<DatasetVersion>(`/projects/${props.projectId}/datasets/${props.datasetId}`, {
      signal: active.signal,
    })
      .then((result) => {
        if (result?.id !== props.datasetId || !result.report?.splits)
          throw new Error('版本信息不完整，请重试')
        if (!active.signal.aborted) version.value = result
      })
      .catch((cause) => {
        if (!active.signal.aborted) versionError.value = message(cause)
      }),
    request<StorageOverview>(`/storage/training?task=${props.taskId}`, {
      signal: active.signal,
      timeoutMs: 20000,
    })
      .then((result) => {
        if (
          !Array.isArray(result?.items) ||
          result.items.some(
            (item) =>
              !Array.isArray(item.tasks) ||
              typeof item.kind !== 'string' ||
              typeof item.key !== 'string',
          )
        )
          throw new Error('占用信息不完整，请重试')
        if (!active.signal.aborted) storage.value = result
      })
      .catch((cause) => {
        if (!active.signal.aborted) storageError.value = message(cause)
      }),
  ])
  if (!active.signal.aborted) busy.value = false
}
onMounted(load)
onUnmounted(() => controller?.abort())
</script>
<template>
  <section class="training-lineage" aria-label="训练数据来源与占用">
    <header>
      <h4><Database :size="17" />数据来源与占用</h4>
      <NButton text :disabled="busy" :loading="busy" @click="load"
        ><RefreshCw :size="14" />刷新来源与占用</NButton
      >
    </header>
    <div class="source-version">
      <span class="muted">使用的数据集</span>
      <RouterLink :to="`/projects/${projectId}/datasets?version=${datasetId}`">{{
        version?.name ?? '查看训练所用版本'
      }}</RouterLink>
      <RouterLink
        v-if="version?.source_validation_id"
        :to="{
          path: `/projects/${projectId}/validation`,
          query: { view: 'reviews', run: version.source_validation_id },
        }"
        >查看来源复核</RouterLink
      >
      <span v-if="version" class="snapshot-counts"
        >训练 {{ version.report.splits.train }} 张 · 验证 {{ version.report.splits.val }} 张 · 测试
        {{ version.report.splits.test }} 张</span
      >
    </div>
    <p class="explanation">
      训练读取此版本生成的数据包与解压副本，使用版本冻结的标注和划分。当前图片标注的后续修改不会改变这次训练。
    </p>
    <NAlert v-if="versionError" type="warning" :show-icon="false"
      >版本详情暂不可读取：{{ versionError }}</NAlert
    >
    <p v-if="busy" class="muted">正在查询数据来源与文件占用…</p>
    <NAlert v-if="storageError" type="warning" :show-icon="false"
      >缓存占用未知：{{ storageError }}</NAlert
    >
    <template v-if="storage">
      <NAlert v-if="storage.trainer_state !== 'available'" type="warning" :show-icon="false"
        >训练端暂不可访问，图片副本及模型结果的占用未知；平台数据包仍可查看。</NAlert
      >
      <div class="source-sizes">
        <div>
          <span>任务图片副本</span><strong>{{ amount(copies) }}</strong
          ><small>任务独立保存的解压数据</small>
        </div>
        <div>
          <span>关联共用数据包</span><strong>{{ amount(shared, true) }}</strong
          ><small>资源去重统计，不是此任务独占</small>
        </div>
        <div>
          <span>模型、结果与日志</span><strong>{{ amount(results) }}</strong
          ><small>清理缓存时保留</small>
        </div>
      </div>
    </template>
    <footer>
      <span>缓存清理后可重新生成，原图与版本仍保留。</span
      ><RouterLink :to="`/system/storage?section=training&task=${taskId}`"
        ><HardDrive :size="15" />查看此任务缓存</RouterLink
      >
    </footer>
  </section>
</template>
<style scoped>
.training-lineage {
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 16px 20px;
  margin: 18px 0;
  background: var(--surface-soft);
}
header,
h4,
footer,
footer a,
.source-version {
  display: flex;
  align-items: center;
  gap: 10px;
}
header,
footer {
  justify-content: space-between;
}
h4 {
  margin: 0;
  font-size: 14px;
}
h4 svg,
footer svg {
  color: var(--accent);
}
.source-version {
  margin-top: 14px;
  flex-wrap: wrap;
  font-size: 13px;
}
.snapshot-counts {
  font-size: 12px;
  color: var(--text-secondary);
}
.explanation,
footer {
  color: var(--text-secondary);
  font-size: 12px;
  line-height: 1.8;
}
.source-sizes {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 18px;
  margin: 16px 0;
}
.source-sizes > div {
  display: grid;
  gap: 6px;
  border-left: 2px solid var(--border);
  padding-left: 12px;
}
.source-sizes span,
.source-sizes small {
  color: var(--text-secondary);
  font-size: 12px;
}
.source-sizes strong {
  font-size: 18px;
  font-variant-numeric: tabular-nums;
}
</style>
