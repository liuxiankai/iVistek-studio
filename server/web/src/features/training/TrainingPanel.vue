<script setup lang="ts">
import { runsModels } from '../accounts/session'
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { NAlert, NButton, NProgress, NTable, NTag, useMessage } from 'naive-ui'
import { Plus, RefreshCw, Layers, ListVideo, Square, RotateCcw } from '@lucide/vue'
import PagePagination from '../../components/PagePagination.vue'
import AppDialog from '../../components/AppDialog.vue'
import { request, message } from '../../lib/http'
import { dateLabel, projectPath, type Page, type Project } from '../projects/api'
import TrainingCreateDialog from './TrainingCreateDialog.vue'
import ModelVersions from './ModelVersions.vue'
import TrainingHistory from './TrainingHistory.vue'
import TrainingLineage from './TrainingLineage.vue'
import { metricLabels, stateLabels, terminal, type ModelVersion, type TrainingTask } from './api'

const props = defineProps<{ project: Project }>()
const route = useRoute(),
  router = useRouter(),
  notices = useMessage()
const tasks = ref<TrainingTask[]>([]),
  models = ref<ModelVersion[]>([]),
  selected = ref<TrainingTask | null>(null)
const page = ref(1),
  pageSize = ref(20),
  total = ref(0),
  modelPage = ref(1),
  modelPageSize = ref(20),
  modelTotal = ref(0),
  loading = ref(false),
  error = ref('')
const creating = ref(false),
  retry = ref<TrainingTask | null>(null),
  cancelling = ref(false),
  cancelDialog = ref(false)
const loaded = ref(false)
const showTasks = computed(
  () =>
    typeof route.query.task === 'string' ||
    route.query.view === 'tasks' ||
    (route.query.view !== 'models' && loaded.value && !modelTotal.value && total.value > 0),
)
const cancelError = ref(''),
  datasetId = ref('')
const base = projectPath(props.project.id)
const controller = new AbortController()
let timer: ReturnType<typeof setTimeout> | undefined
let detailSequence = 0
const percent = computed(() =>
  selected.value
    ? Math.min(100, Math.round((selected.value.epoch / selected.value.options.epochs) * 100))
    : 0,
)
const metrics = computed(() =>
  Object.entries(selected.value?.metrics ?? {}).filter(([key]) => key in metricLabels),
)
async function select(task: TrainingTask | string) {
  const sequence = ++detailSequence
  const id = typeof task === 'string' ? task : task.id
  try {
    const value = await request<TrainingTask>(`${base}/training/${encodeURIComponent(id)}`, {
      signal: controller.signal,
    })
    if (sequence === detailSequence) selected.value = value
  } catch (cause) {
    if (!controller.signal.aborted && sequence === detailSequence) error.value = message(cause)
  }
}
async function load(quiet = false) {
  if (loading.value || controller.signal.aborted) return
  const sequence = detailSequence
  loading.value = true
  error.value = ''
  try {
    const [taskPage, versions] = await Promise.all([
      request<Page<TrainingTask>>(
        `${base}/training?page=${page.value}&page_size=${pageSize.value}`,
        {
          signal: controller.signal,
        },
      ),
      request<Page<ModelVersion>>(
        `${base}/models?page=${modelPage.value}&page_size=${modelPageSize.value}`,
        {
          signal: controller.signal,
        },
      ),
    ])
    tasks.value = taskPage.items
    total.value = taskPage.total
    models.value = versions.items
    modelTotal.value = versions.total
    loaded.value = true
    const current =
      selected.value ?? (typeof route.query.task === 'string' ? route.query.task : tasks.value[0])
    if (showTasks.value && current && sequence === detailSequence) await select(current)
  } catch (cause) {
    if (!controller.signal.aborted) error.value = message(cause)
  } finally {
    loading.value = false
    if (!quiet) schedule()
  }
}
function schedule() {
  clearTimeout(timer)
  timer = setTimeout(async () => {
    if (!document.hidden) await load(true)
    if (!controller.signal.aborted) schedule()
  }, 3000)
}
function create(task: TrainingTask | null = null) {
  retry.value = task
  creating.value = true
}
function openNew() {
  datasetId.value = ''
  create()
}
function openCancel() {
  cancelError.value = ''
  cancelDialog.value = true
}
async function created(task: TrainingTask) {
  creating.value = false
  selected.value = task
  page.value = 1
  datasetId.value = ''
  notices.success('训练任务已创建')
  await router.replace({ query: { task: task.id } })
  await load()
}
async function changePage(value: number, kind: 'tasks' | 'models') {
  if (kind === 'tasks') page.value = value
  else modelPage.value = value
  await load()
}
async function cancel() {
  if (!selected.value || cancelling.value) return
  cancelling.value = true
  cancelError.value = ''
  try {
    selected.value = await request<TrainingTask>(`${base}/training/${selected.value.id}/cancel`, {
      method: 'POST',
      signal: controller.signal,
    })
    cancelDialog.value = false
    notices.info('取消请求已保存，等待训练端确认')
    await load()
  } catch (cause) {
    if (!controller.signal.aborted) cancelError.value = message(cause)
  } finally {
    cancelling.value = false
  }
}
onMounted(() => load())
watch(
  () => route.query.dataset,
  (value) => {
    datasetId.value = typeof value === 'string' ? value : ''
    if (datasetId.value && !(props.project.archived || !runsModels(props.project))) create()
    else creating.value = false
  },
  { immediate: true },
)
function closeCreate() {
  creating.value = false
  if (route.query.dataset) void router.replace({ query: { ...route.query, dataset: undefined } })
}
function chooseTask(task: TrainingTask) {
  if (route.query.task === task.id) void select(task)
  else void router.push({ query: { task: task.id } })
}
watch([() => route.query.task, () => route.query.view], ([value]) => {
  ++detailSequence
  selected.value = null
  error.value = ''
  if (!showTasks.value) return
  if (typeof value === 'string') void select(value)
  else if (tasks.value[0]) void select(tasks.value[0])
})
onUnmounted(() => {
  controller.abort()
  clearTimeout(timer)
})
</script>
<template>
  <section class="training-panel">
    <header class="panel-heading training-heading">
      <nav aria-label="训练与模型视图" class="training-views">
        <RouterLink
          :to="{ query: { view: 'models' } }"
          :aria-current="!showTasks ? 'page' : undefined"
          aria-label="模型版本"
          ><Layers :size="16" />模型版本 <span v-if="loaded">{{ modelTotal }}</span></RouterLink
        >
        <RouterLink
          :to="{ query: { view: 'tasks' } }"
          :aria-current="showTasks ? 'page' : undefined"
          aria-label="训练任务"
          ><ListVideo :size="16" />训练任务 <span v-if="loaded">{{ total }}</span></RouterLink
        >
      </nav>
      <div class="project-header-actions">
        <NButton :loading="loading" @click="load()"><RefreshCw :size="14" />刷新</NButton
        ><NButton
          type="primary"
          :disabled="project.archived || !runsModels(project)"
          @click="openNew"
          ><Plus :size="15" />创建训练</NButton
        >
      </div>
    </header>
    <NAlert v-if="error" type="error" :show-icon="false" role="alert" class="feedback">{{
      error
    }}</NAlert>
    <p v-if="!loaded && !error" class="loading-state" role="status">正在加载模型与训练记录…</p>
    <section v-if="loaded && !showTasks" class="training-models" aria-label="模型版本">
      <ModelVersions
        :models="models"
        :project="project"
        :first-page="modelPage === 1"
        :task-count="total"
      />
      <PagePagination
        v-if="modelTotal > modelPageSize || modelPage > 1"
        :page="modelPage"
        :total="modelTotal"
        :page-size="modelPageSize"
        :busy="loading"
        @change="changePage($event, 'models')"
        @size-change="
          ($event) => {
            modelPageSize = $event
            changePage(1, 'models')
          }
        "
      />
    </section>
    <template v-if="loaded && showTasks">
      <div v-if="!tasks.length" class="empty-state">
        <h3>还没有训练任务</h3>
        <p>先完成标注并创建数据集版本，再开始第一轮训练。</p>
        <RouterLink :to="`/projects/${project.id}/datasets`">查看数据集版本</RouterLink>
      </div>
      <section v-else class="training-tasks" aria-label="训练任务列表">
        <NTable :single-line="false" size="small"
          ><thead>
            <tr>
              <th>训练任务</th>
              <th>状态</th>
              <th>训练轮次</th>
              <th>初始模型</th>
              <th>创建日期</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="task in tasks"
              :key="task.id"
              :class="{ 'training-selected': selected?.id === task.id }"
            >
              <td>{{ task.name }}</td>
              <td>
                <NTag
                  size="small"
                  :bordered="false"
                  :type="
                    task.state === 'succeeded'
                      ? 'success'
                      : task.state === 'failed'
                        ? 'error'
                        : 'default'
                  "
                  >{{
                    task.cancel_requested && !terminal.has(task.state)
                      ? '请求取消中'
                      : stateLabels[task.state]
                  }}</NTag
                >
              </td>
              <td>{{ task.epoch }} / {{ task.options.epochs }}</td>
              <td>{{ task.options.preset || '项目模型版本' }}</td>
              <td>{{ dateLabel(task.created_at) }}</td>
              <td><NButton text type="primary" @click="chooseTask(task)">查看训练</NButton></td>
            </tr>
          </tbody></NTable
        >
        <PagePagination
          :page="page"
          :total="total"
          :page-size="pageSize"
          :busy="loading"
          @change="changePage($event, 'tasks')"
          @size-change="
            ($event) => {
              pageSize = $event
              changePage(1, 'tasks')
            }
          "
        />
      </section>
      <section v-if="selected" class="training-detail">
        <header class="panel-heading">
          <div>
            <h3>{{ selected.name }}</h3>
            <p>
              {{ stateLabels[selected.state] }} · {{ selected.options.image_size }} 像素 · 每批
              {{ selected.options.batch }} 张 ·
              {{
                selected.options.device === 'auto'
                  ? '自动选择设备'
                  : selected.options.device === 'cpu'
                    ? 'CPU'
                    : `GPU ${selected.options.device}`
              }}
            </p>
          </div>
          <div class="project-header-actions">
            <NButton
              v-if="!terminal.has(selected.state)"
              :disabled="selected.cancel_requested || !runsModels(project)"
              @click="openCancel"
              ><Square :size="14" />{{
                selected.cancel_requested ? '等待取消确认' : '取消训练'
              }}</NButton
            ><NButton
              v-else
              :disabled="project.archived || !runsModels(project)"
              @click="create(selected)"
              ><RotateCcw :size="14" />重新创建训练</NButton
            >
          </div>
        </header>
        <NAlert v-if="selected.error" type="warning" :show-icon="false" class="feedback">{{
          selected.error
        }}</NAlert>
        <NProgress
          type="line"
          :percentage="percent"
          :status="
            selected.state === 'failed'
              ? 'error'
              : selected.state === 'succeeded'
                ? 'success'
                : 'default'
          "
        />
        <p v-if="selected.state !== 'succeeded'" class="muted">
          已完成 {{ selected.epoch }} / {{ selected.options.epochs }} 轮；轮次完成后更新。100%
          后仍需验证并保存模型。
        </p>
        <p v-else class="muted">
          已完成 {{ selected.epoch }} / {{ selected.options.epochs }} 轮，模型已校验保存。
        </p>
        <div v-if="metrics.length" class="training-metrics">
          <div v-for="[key, value] in metrics" :key="key">
            <span>{{ metricLabels[key] }}</span
            ><strong>{{ (value * 100).toFixed(1) }}%</strong>
          </div>
        </div>
        <p v-if="metrics.length" class="muted">
          {{
            selected.evidence?.final_evaluated || selected.state === 'succeeded'
              ? '以上为 best.pt 的最终验证指标。'
              : '以上为最近完成轮次的验证指标。'
          }}
          训练指标不等于固定阈值下的验证结果；不同评估条件不能直接排名。
        </p>
        <TrainingHistory :task="selected" />
        <TrainingLineage
          :key="selected.id"
          :project-id="project.id"
          :task-id="selected.id"
          :dataset-id="selected.dataset_id"
        />
        <details class="training-log">
          <summary>训练日志</summary>
          <pre>{{ selected.log_tail || '等待训练端输出日志…' }}</pre>
        </details>
      </section>
    </template>
    <TrainingCreateDialog
      v-if="creating"
      :key="datasetId"
      :project-id="project.id"
      :dataset-id="datasetId"
      :retry="retry"
      @close="closeCreate"
      @created="created"
    />
    <AppDialog v-if="cancelDialog" title="取消训练" :busy="cancelling" @close="cancelDialog = false"
      ><div class="dialog-body">
        <p>确认停止当前训练？任务记录和日志会保留；未完成的任务不会生成可用模型版本。</p>
        <NAlert v-if="cancelError" type="error" :show-icon="false" role="alert">{{
          cancelError
        }}</NAlert>
      </div>
      <footer class="dialog-footer">
        <NButton :disabled="cancelling" @click="cancelDialog = false">继续训练</NButton
        ><NButton type="error" :loading="cancelling" @click="cancel">确认取消训练</NButton>
      </footer></AppDialog
    >
  </section>
</template>

<style scoped>
.training-heading {
  margin-bottom: 20px;
}
.training-views {
  display: inline-flex;
  gap: 3px;
  padding: 4px;
  border-radius: 8px;
  background: var(--surface-soft);
}
.training-views a {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px 12px;
  color: var(--muted);
  border-radius: 5px;
}
.training-views a[aria-current] {
  color: var(--accent);
  background: var(--surface);
  box-shadow: 0 1px 3px var(--border);
  font-weight: 600;
}
.training-views span {
  font-size: 12px;
  font-variant-numeric: tabular-nums;
}
.training-models {
  margin: 0;
  padding: 0;
  border: 0;
}
@media (prefers-reduced-motion: no-preference) {
  .training-views a {
    transition:
      color 150ms ease-out,
      background-color 150ms ease-out;
  }
}
</style>
