<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate, useRoute, useRouter } from 'vue-router'
import { NAlert, NButton, NCheckbox } from 'naive-ui'
import { RefreshCw, ShieldCheck } from '@lucide/vue'
import AppDialog from '../../components/AppDialog.vue'
import { request, message } from '../../lib/http'
import {
  bytes,
  canClean,
  identity,
  resourceNames,
  useTrainingCleanup,
  type StorageOverview,
  type StorageResource,
} from './useTrainingCleanup'
const data = ref<StorageOverview>()
const route = useRoute(),
  router = useRouter()
const taskFilter = computed(() => (typeof route.query.task === 'string' ? route.query.task : ''))
let loadController: AbortController | undefined
const page = ref(1),
  loading = ref(false),
  error = ref(''),
  onlyCleanable = ref(false),
  selected = ref<string[]>([])
const {
  batch,
  open: confirming,
  checking,
  running,
  stopRequested,
  error: cleanupError,
  persistenceError,
  outstanding,
  unresolved,
  estimate,
  summary,
  choose,
  check,
  run,
  close,
} = useTrainingCleanup(load)
const locked = computed(
  () => loading.value || checking.value || running.value || confirming.value || unresolved.value,
)
const resources = computed(() => [
  ...new Map((data.value?.items ?? []).map((item) => [identity(item), item])).values(),
])
const cleanable = computed(() => resources.value.filter(canClean))
const shared = computed(() =>
  resources.value.filter((item) => ['package', 'blob'].includes(item.kind)),
)
const visibleShared = computed(() =>
  shared.value.filter((item) => !onlyCleanable.value || canClean(item)),
)
const tasks = computed(
  () =>
    data.value?.tasks ?? [
      ...new Map(
        resources.value.flatMap((item) => item.tasks).map((task) => [task.id, task]),
      ).values(),
    ],
)
const groups = computed(() =>
  tasks.value
    .map((task) => {
      const items = resources.value.filter(
        (item) =>
          !['package', 'blob'].includes(item.kind) &&
          item.tasks.some((linked) => linked.id === task.id),
      )
      return {
        task,
        items,
        cleanable: items.filter(canClean),
        cache: items.filter((item) => item.kind === 'dataset'),
        retained: items.filter((item) => ['outputs', 'records'].includes(item.kind)),
      }
    })
    .filter((group) => !onlyCleanable.value || group.cleanable.length),
)
const selectedItems = computed(() =>
  cleanable.value.filter((item) => selected.value.includes(identity(item))),
)
const allSelected = computed(
  () =>
    cleanable.value.length > 0 &&
    cleanable.value.every((item) => selected.value.includes(identity(item))),
)
const states: Record<string, string> = {
  succeeded: '已完成',
  failed: '失败',
  interrupted: '已中断',
  cancelled: '已取消',
  queued: '排队中',
  running: '训练中',
  cancelling: '取消中',
  preparing: '准备中',
  transferring: '传输中',
  collecting: '接收模型中',
  unknown: '未知',
}
const results: Record<string, string> = {
  completed: '已清理',
  partial: '部分清理',
  blocked: '已跳过',
  changed: '文件已变化',
  interrupted: '已中断',
}
function sum(items: StorageResource[]) {
  return items.reduce((total, item) => total + (item.bytes ?? 0), 0)
}
function amount(items: StorageResource[]) {
  return !items.length || items.every((item) => item.bytes === null)
    ? '未知'
    : `${bytes(sum(items))}${items.some((item) => !item.complete || item.bytes === null) ? '（部分统计）' : ''}`
}
function toggle(items: StorageResource[], checked: boolean) {
  const ids = items.filter(canClean).map(identity)
  selected.value = checked
    ? [...new Set([...selected.value, ...ids])]
    : selected.value.filter((id) => !ids.includes(id))
}
function filter(value: boolean) {
  onlyCleanable.value = value
  selected.value = []
}
async function load() {
  loadController?.abort()
  const active = new AbortController()
  loadController = active
  loading.value = true
  error.value = ''
  selected.value = []
  try {
    const query = taskFilter.value
      ? `task=${encodeURIComponent(taskFilter.value)}`
      : `page=${page.value}`
    const result = await request<StorageOverview>(`/storage/training?${query}`, {
      timeoutMs: 20000,
      signal: active.signal,
    })
    if (active.signal.aborted) return
    data.value = result
    return result
  } catch (cause) {
    if (active.signal.aborted) return
    data.value = undefined
    error.value = message(cause)
  } finally {
    if (!active.signal.aborted) loading.value = false
  }
}
async function navigate(delta: number) {
  if (locked.value) return
  page.value += delta
  await load()
}
function beforeUnload(event: BeforeUnloadEvent) {
  if (running.value) {
    event.preventDefault()
    event.returnValue = ''
  }
}
onBeforeRouteLeave(() => !running.value && !checking.value)
onBeforeRouteUpdate(() => !running.value && !checking.value && !confirming.value)
watch(taskFilter, () => {
  page.value = 1
  data.value = undefined
  void load()
})
onMounted(() => {
  void load()
  window.addEventListener('beforeunload', beforeUnload)
})
onUnmounted(() => {
  loadController?.abort()
  window.removeEventListener('beforeunload', beforeUnload)
})
</script>
<template>
  <section class="training-storage">
    <header class="heading">
      <div>
        <h2>训练缓存</h2>
        <p class="muted">按任务查看占用，集中清理可再生成的数据。</p>
      </div>
      <NButton :disabled="locked" :loading="loading" @click="load"
        ><RefreshCw :size="16" />刷新训练存储</NButton
      >
    </header>
    <NAlert v-if="error" type="error">{{ error }}</NAlert
    ><NAlert v-if="persistenceError" type="warning">{{ persistenceError }}</NAlert>
    <div v-if="taskFilter" class="batch-receipt" aria-label="当前任务范围">
      <span
        >当前仅查看{{
          data?.tasks?.[0] ? `「${data.tasks[0].name}」` : '指定训练任务'
        }}的文件与关联共用数据包。</span
      >
      <NButton
        text
        :disabled="locked"
        @click="router.replace({ query: { ...route.query, task: undefined } })"
        >查看全部训练任务</NButton
      >
    </div>
    <div v-if="batch?.started" class="batch-receipt" role="status">
      <span>{{ summary }}{{ unresolved ? ' · 仍有未确认或未执行项' : '' }}</span
      ><NButton text @click="confirming = true">{{
        unresolved ? '继续上次清理' : '查看清理结果'
      }}</NButton>
    </div>
    <template v-if="data">
      <div class="cache-overview">
        <div>
          <span>本页可清理</span><strong>{{ bytes(sum(cleanable)) }}</strong
          ><small>{{ cleanable.length }} 项缓存，已按资源去重</small>
        </div>
        <div>
          <span>本页关联共用数据包</span
          ><strong>{{ shared.length ? amount(shared) : '0 B' }}</strong
          ><small>{{ shared.length }} 项，只计算一次</small>
        </div>
        <div class="preserved-note">
          <ShieldCheck :size="22" />
          <div>
            <strong>模型与训练结果保留</strong>
            <p>
              原始图片、数据集版本、模型权重、训练结果和日志保留。清理后，下次训练需要重新准备数据。
            </p>
          </div>
        </div>
      </div>
      <NAlert v-if="data.trainer_state !== 'available'" type="warning" :show-icon="false"
        >训练端暂不可访问或尚不支持资源清理，训练端占用未知；可查看平台缓存。</NAlert
      >
      <div class="toolbar">
        <div class="filters">
          <button
            :class="{ active: !onlyCleanable }"
            :aria-pressed="!onlyCleanable"
            :disabled="locked"
            @click="filter(false)"
          >
            全部资源</button
          ><button
            :class="{ active: onlyCleanable }"
            :aria-pressed="onlyCleanable"
            :disabled="locked"
            @click="filter(true)"
          >
            可清理资源
          </button>
        </div>
        <NCheckbox
          :checked="allSelected"
          :indeterminate="selected.length > 0 && !allSelected"
          :disabled="locked || !cleanable.length"
          :aria-disabled="locked || !cleanable.length"
          @update:checked="(checked) => toggle(cleanable, checked)"
          >选择本页全部可清理缓存</NCheckbox
        >
      </div>
      <section aria-label="任务文件">
        <div class="heading section-heading">
          <h3>任务文件</h3>
          <span class="muted">每个任务独立保存的图片副本与训练结果</span>
        </div>
        <p v-if="!groups.length" class="empty-resources">
          {{ data.total ? '本页没有符合条件的任务文件' : '暂无训练任务' }}
        </p>
        <article v-for="group in groups" :key="group.task.id" class="task-card">
          <div class="task-row">
            <NCheckbox
              :aria-label="`选择任务缓存 ${group.task.name}`"
              :checked="
                group.cleanable.length > 0 &&
                group.cleanable.every((item) => selected.includes(identity(item)))
              "
              :disabled="locked || !group.cleanable.length"
              :aria-disabled="locked || !group.cleanable.length"
              @update:checked="(checked) => toggle(group.cleanable, checked)"
            />
            <div class="task-name">
              <RouterLink
                v-if="group.task.project_id"
                :to="`/projects/${group.task.project_id}/training?task=${group.task.id}`"
                >{{ group.task.name }}</RouterLink
              ><strong v-else>{{ group.task.name }}</strong
              ><small
                >{{ group.task.project_name ?? '其他平台任务' }} ·
                {{ states[group.task.state] ?? '未知' }}</small
              ><RouterLink
                v-if="group.task.dataset_id && group.task.project_id"
                class="dataset-link"
                :to="`/projects/${group.task.project_id}/datasets?version=${group.task.dataset_id}`"
                >{{ group.task.dataset_name }}</RouterLink
              ><small v-else>{{ group.task.dataset_name }}</small>
            </div>
            <div class="stat">
              <span>图片副本</span><strong>{{ amount(group.cache) }}</strong>
            </div>
            <div class="stat">
              <span>模型、结果与日志</span><strong>{{ amount(group.retained) }}</strong
              ><small>保留</small>
            </div>
            <div class="stat">
              <span>可释放</span><strong>{{ bytes(sum(group.cleanable)) }}</strong>
            </div>
            <NButton
              :aria-label="`清理任务缓存 ${group.task.name}`"
              :disabled="locked || !group.cleanable.length"
              @click="choose(group.cleanable)"
              >清理缓存</NButton
            >
          </div>
          <details class="resource-details">
            <summary>查看资源明细与保留原因</summary>
            <p v-if="!group.items.length">训练端未返回此任务的文件统计，占用未知。</p>
            <div v-for="item in group.items" :key="identity(item)" class="resource-row">
              <span>{{ resourceNames[item.kind] ?? '其他资源' }}</span
              ><strong>{{ bytes(item.bytes) }}</strong>
              <p>{{ item.reason }}</p>
              <NButton
                v-if="item.kind === 'dataset'"
                size="small"
                :aria-label="`清理${resourceNames[item.kind]} ${group.task.name}`"
                :disabled="locked || !canClean(item)"
                @click="choose([item])"
                >清理</NButton
              ><span v-else>保留</span>
            </div>
          </details>
        </article>
      </section>
      <section aria-label="共用数据包">
        <div class="heading section-heading">
          <h3>共用数据包</h3>
          <span class="muted">同一份资源只列一次，可能关联其他页的任务</span>
        </div>
        <p v-if="!visibleShared.length" class="empty-resources">本页没有符合条件的共用数据包</p>
        <article v-for="item in visibleShared" :key="identity(item)" class="shared-card">
          <NCheckbox
            :aria-label="`选择${resourceNames[item.kind]} ${item.tasks[0]?.name ?? ''}`"
            :checked="selected.includes(identity(item))"
            :disabled="locked || !canClean(item)"
            :aria-disabled="locked || !canClean(item)"
            @update:checked="(checked) => toggle([item], checked)"
          />
          <div class="shared-description">
            <strong>{{ resourceNames[item.kind] }}</strong>
            <p>{{ item.reason }}</p>
            <details v-if="item.tasks.length">
              <summary>查看关联任务（{{ item.tasks.length }} 项登记）</summary>
              <div v-for="task in item.tasks" :key="task.id">
                <RouterLink
                  v-if="task.project_id"
                  :to="`/projects/${task.project_id}/training?task=${task.id}`"
                  >{{ task.project_name }} / {{ task.name }}</RouterLink
                ><span v-else>{{ task.name }}</span
                ><span class="muted"> · {{ states[task.state] ?? '未知' }}</span>
              </div>
            </details>
          </div>
          <div class="stat">
            <strong>{{ bytes(item.bytes) }}</strong
            ><small>{{
              canClean(item) ? '可清理' : item.bytes === 0 ? '已清理 / 无文件' : '暂不可清理'
            }}</small>
          </div>
          <NButton
            :aria-label="`清理${resourceNames[item.kind]} ${item.tasks[0]?.name ?? ''}`"
            :disabled="locked || !canClean(item)"
            @click="choose([item])"
            >清理</NButton
          >
        </article>
      </section>
      <div
        v-if="selectedItems.length"
        class="batch-toolbar"
        role="region"
        aria-label="批量清理缓存"
      >
        <span
          >已选 <strong>{{ selectedItems.length }}</strong> 项 · 预计释放
          <strong>{{ bytes(sum(selectedItems)) }}</strong></span
        >
        <div>
          <NButton :disabled="locked" @click="selected = []">取消选择</NButton
          ><NButton type="primary" :disabled="locked" @click="choose(selectedItems)"
            >清理所选缓存</NButton
          >
        </div>
      </div>
      <div v-if="data.total" class="storage-pagination">
        <span>共 {{ data.total }} 个任务 · 第 {{ page }} 页</span
        ><NButton :disabled="locked || page === 1" @click="navigate(-1)">上一页</NButton
        ><NButton :disabled="locked || page * data.page_size >= data.total" @click="navigate(1)"
          >下一页</NButton
        >
      </div>
    </template>
    <p v-else-if="loading" class="empty-resources">正在核对训练文件…</p>
    <details class="cleanup-notes">
      <summary>统计与清理范围</summary>
      <p>
        每页检查 10
        个训练任务。共用数据包在本页去重，可能出现在其他页，不应跨页相加。关联清单可能截断，执行时仍检查全部关联任务。正在使用、最近一小时使用过或无法完整统计的缓存会保留。
      </p>
      <p>
        批量清理逐项执行，可停止后续项，已完成的清理不能撤销。进度保存在当前浏览器标签页，刷新后可查看并继续，不会自动开始清理。部分失败或文件变化的资源需刷新后重新选择确认。
      </p>
    </details>
    <AppDialog
      v-if="confirming"
      title="确认清理训练缓存"
      :busy="running || checking"
      wide
      @close="close"
      ><div class="dialog-body">
        <p v-if="checking">正在重新核对所选缓存的状态与大小…</p>
        <template v-if="batch"
          ><div class="confirmation-summary">
            <div>
              <span>选中资源</span><strong>{{ batch.selected }} 项</strong>
            </div>
            <div>
              <span>本次清理</span><strong>{{ batch.operations.length }} 项</strong>
            </div>
            <div>
              <span>预计释放</span><strong>{{ bytes(estimate) }}</strong>
            </div>
          </div>
          <p>
            原始图片、数据集版本、模型权重、训练结果和日志保留。清理后需要重新生成或传输缓存，执行前会再次核对占用及文件变化。
          </p>
          <p v-if="batch.started" class="batch-progress">{{ summary }}</p>
          <div class="operation-list">
            <div v-for="op in batch.operations" :key="op.payload.request_id" class="operation-row">
              <div>
                <strong>{{ op.label }}</strong
                ><small>{{
                  op.result?.reason ||
                  op.error ||
                  (op.state === 'running'
                    ? '正在清理…'
                    : op.state === 'unknown'
                      ? '结果未确认，重试将沿用原请求'
                      : '等待执行')
                }}</small>
              </div>
              <div>
                <span>{{
                  op.result
                    ? results[op.result.state]
                    : op.state === 'running'
                      ? '执行中'
                      : op.state === 'unknown'
                        ? '待确认'
                        : '待执行'
                }}</span
                ><small>{{
                  op.result ? `确认释放 ${bytes(op.result.released_bytes)}` : bytes(op.estimate)
                }}</small>
              </div>
            </div>
          </div>
          <details v-if="batch.skipped.length" open>
            <summary>{{ batch.skipped.length }} 项本次跳过</summary>
            <ul>
              <li v-for="item in batch.skipped" :key="item.label">
                {{ item.label }}：{{ item.reason }}
              </li>
            </ul>
          </details>
          <p v-if="!batch.operations.length">所选缓存当前均不可清理。</p></template
        ><NAlert v-if="cleanupError" type="error" :show-icon="false">{{ cleanupError }}</NAlert
        ><NAlert v-if="persistenceError" type="warning" :show-icon="false">{{
          persistenceError
        }}</NAlert>
      </div>
      <div class="dialog-footer">
        <NButton :disabled="running || checking" @click="close">{{
          batch?.started ? (outstanding.length ? '收起' : '完成') : '取消'
        }}</NButton
        ><NButton v-if="running" :disabled="stopRequested" @click="stopRequested = true">{{
          stopRequested ? '将在当前项结束后停止' : '停止后续清理'
        }}</NButton
        ><NButton v-else-if="!batch" :disabled="checking" @click="check">重新检查</NButton
        ><NButton v-else-if="outstanding.length" type="primary" :disabled="checking" @click="run">{{
          batch.started ? '继续清理未确认项' : '确认清理缓存'
        }}</NButton>
      </div></AppDialog
    >
  </section>
</template>
<style scoped>
.training-storage {
  padding: 24px;
  border: 1px solid var(--border);
  border-radius: 12px;
  background: var(--surface);
}
.heading,
.storage-pagination {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  flex-wrap: wrap;
}
h2,
h3 {
  margin: 0;
}
h2 {
  font-size: 18px;
}
h3 {
  font-size: 15px;
}
.heading p {
  margin: 6px 0 0;
}
.section-heading {
  margin: 22px 0 12px;
}
.section-heading .muted {
  font-size: 12px;
}
.cache-overview {
  display: grid;
  grid-template-columns: 1fr 1fr 1.7fr;
  gap: 16px;
  margin: 24px 0;
}
.cache-overview > div {
  padding: 18px;
  background: var(--surface-soft);
  border-radius: 10px;
  display: grid;
  gap: 8px;
}
.cache-overview strong {
  font-size: 25px;
}
.cache-overview span,
.cache-overview small,
.stat span,
.stat small,
.task-name small,
.shared-description p {
  color: var(--text-secondary);
  font-size: 12px;
}
.cache-overview .preserved-note {
  display: flex;
  gap: 12px;
  align-items: flex-start;
}
.preserved-note svg {
  color: var(--accent);
  flex-shrink: 0;
}
.preserved-note strong {
  font-size: 14px;
}
.preserved-note p {
  font-size: 12px;
  line-height: 1.8;
  margin: 7px 0 0;
  color: var(--text-secondary);
}
.toolbar {
  margin: 20px 0;
  flex-wrap: wrap;
}
.filters {
  display: flex;
  gap: 4px;
  padding: 4px;
  background: var(--surface-soft);
  border-radius: 8px;
}
.filters button {
  border: 0;
  background: none;
  color: var(--text-secondary);
  font: inherit;
  font-size: 13px;
  padding: 6px 12px;
  cursor: pointer;
  border-radius: 5px;
}
.filters button.active {
  background: var(--surface);
  color: var(--accent);
}
.task-card,
.shared-card {
  border: 1px solid var(--border);
  border-radius: 10px;
  margin-bottom: 10px;
  padding: 16px;
}
.task-row {
  display: grid;
  grid-template-columns:
    20px minmax(140px, 1.5fr) minmax(90px, 1fr) minmax(120px, 1fr) minmax(90px, 0.8fr)
    auto;
  gap: 16px;
  align-items: center;
}
.task-name,
.stat {
  display: grid;
  gap: 5px;
  min-width: 0;
}
.task-name a,
.task-name strong {
  overflow-wrap: anywhere;
  font-weight: 500;
}
.task-name .dataset-link {
  font-size: 12px;
  font-weight: normal;
}
.stat strong {
  font-size: 14px;
  font-variant-numeric: tabular-nums;
}
.resource-details {
  border-top: 1px solid var(--border);
  padding-top: 10px;
  margin-top: 12px;
  font-size: 12px;
  color: var(--text-secondary);
}
summary {
  cursor: pointer;
}
.resource-row {
  display: grid;
  grid-template-columns: 150px 90px 1fr 60px;
  gap: 12px;
  align-items: center;
  padding: 8px 0;
}
.resource-row strong {
  font-weight: 500;
}
.resource-row p {
  margin: 0;
  line-height: 1.7;
}
.shared-card {
  display: flex;
  align-items: center;
  gap: 16px;
}
.shared-description {
  flex: 1;
  min-width: 0;
}
.shared-description > strong {
  font-size: 13px;
}
.shared-description p {
  margin: 6px 0;
}
.shared-description details {
  font-size: 12px;
  line-height: 1.9;
}
.shared-description details > div {
  overflow-wrap: anywhere;
}
.shared-card .stat {
  min-width: 100px;
}
.batch-toolbar {
  position: sticky;
  bottom: 80px;
  z-index: 5;
  background: var(--surface);
  border: 1px solid var(--accent);
  border-radius: 10px;
  padding: 14px 16px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  flex-wrap: wrap;
  box-shadow: var(--shadow-raised);
}
.batch-toolbar > div {
  display: flex;
  gap: 8px;
}
.batch-receipt {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  background: var(--accent-soft);
  border-radius: 8px;
  padding: 12px 16px;
  margin: 16px 0;
}
.batch-receipt > span {
  flex: 1;
}
.storage-pagination {
  justify-content: flex-end;
  margin: 20px 0;
}
.cleanup-notes {
  border-top: 1px solid var(--border);
  padding-top: 16px;
  margin-top: 20px;
  font-size: 12px;
  color: var(--text-secondary);
  line-height: 1.8;
}
.empty-resources {
  padding: 28px;
  text-align: center;
  color: var(--muted);
}
.confirmation-summary {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 12px;
}
.confirmation-summary > div {
  display: grid;
  gap: 8px;
  background: var(--surface-soft);
  padding: 16px;
  border-radius: 8px;
}
.confirmation-summary span {
  font-size: 12px;
  color: var(--muted);
}
.confirmation-summary strong {
  font-size: 23px;
}
.batch-progress {
  color: var(--accent);
  font-weight: 600;
}
.operation-list {
  max-height: 320px;
  overflow-y: auto;
  margin: 16px 0;
}
.operation-row {
  display: flex;
  justify-content: space-between;
  gap: 16px;
  padding: 12px 0;
  border-bottom: 1px solid var(--border);
  font-size: 13px;
}
.operation-row > div {
  display: grid;
  gap: 6px;
}
.operation-row > div:first-child {
  flex: 1;
  min-width: 0;
  overflow-wrap: anywhere;
}
.operation-row > div:last-child {
  text-align: right;
  min-width: 100px;
}
.operation-row small {
  color: var(--text-secondary);
  line-height: 1.7;
}
@media (max-width: 1100px) {
  .cache-overview {
    grid-template-columns: 1fr 1fr;
  }
  .cache-overview .preserved-note {
    grid-column: 1/-1;
  }
  .task-row {
    grid-template-columns: 20px repeat(3, minmax(0, 1fr));
  }
  .task-row > .stat:nth-child(3) {
    grid-column: 2;
  }
  .task-row .task-name {
    grid-column: 2/-1;
  }
  .task-row > .n-button {
    grid-column: 2/-1;
    justify-self: end;
  }
  .resource-row {
    grid-template-columns: 1fr auto;
  }
  .shared-card {
    flex-wrap: wrap;
  }
}
@media (max-width: 650px) {
  .task-row {
    grid-template-columns: 20px minmax(0, 1fr);
  }
  .task-row > .stat {
    grid-column: 2;
  }
  .shared-description {
    flex-basis: calc(100% - 40px);
  }
  .shared-card .stat {
    margin-left: 36px;
  }
  .training-storage {
    padding: 16px;
  }
  .confirmation-summary {
    grid-template-columns: 1fr;
  }
  .operation-row {
    flex-wrap: wrap;
  }
  .cache-overview {
    grid-template-columns: 1fr;
  }
}
</style>
