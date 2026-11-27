<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { NAlert, NButton, NProgress, NTable, NTag, useMessage } from 'naive-ui'
import { Plus, RefreshCw, Download, Square, RotateCcw } from '@lucide/vue'
import PagePagination from '../../components/PagePagination.vue'
import AppDialog from '../../components/AppDialog.vue'
import { request, message } from '../../lib/http'
import { dateLabel, projectPath, type Page, type Project } from '../projects/api'
import TrainingCreateDialog from './TrainingCreateDialog.vue'
import ModelExportDialog from './ModelExportDialog.vue'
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
const exporting = ref<ModelVersion | null>(null)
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
async function select(task: TrainingTask) {
  const sequence = ++detailSequence
  try {
    const value = await request<TrainingTask>(`${base}/training/${task.id}`, {
      signal: controller.signal,
    })
    if (sequence === detailSequence) selected.value = value
  } catch (cause) {
    if (!controller.signal.aborted) error.value = message(cause)
  }
}
async function load(quiet = false) {
  if (loading.value || controller.signal.aborted) return
  loading.value = true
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
    const current = selected.value ?? tasks.value[0]
    if (current) await select(current)
    error.value = ''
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
  await router.replace({ query: {} })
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
onMounted(async () => {
  await load()
  if (typeof route.query.task === 'string') {
    try {
      const task = await request<TrainingTask>(
        `${base}/training/${encodeURIComponent(route.query.task)}`,
        { signal: controller.signal },
      )
      if (!controller.signal.aborted) await select(task)
    } catch (cause) {
      if (!controller.signal.aborted) error.value = message(cause)
    }
  }
  if (typeof route.query.dataset === 'string' && !props.project.archived) {
    datasetId.value = route.query.dataset
    create()
  }
})
onUnmounted(() => {
  controller.abort()
  clearTimeout(timer)
})
</script>
<template>
  <section class="training-panel" :class="{ 'has-selection': selected, 'has-error': error }">
    <header class="panel-heading">
      <div>
        <h2>模型训练</h2>
        <p>选择数据集版本，跟踪训练过程，保留每次模型结果。</p>
      </div>
      <div class="project-header-actions">
        <NButton :loading="loading" @click="load()"><RefreshCw :size="14" />刷新</NButton
        ><NButton type="primary" :disabled="project.archived" @click="openNew"
          ><Plus :size="15" />创建训练</NButton
        >
      </div>
    </header>
    <NAlert v-if="error" type="error" :show-icon="false" role="alert" class="feedback">{{
      error
    }}</NAlert>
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
            <td><NButton text type="primary" @click="select(task)">查看训练</NButton></td>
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
            :disabled="selected.cancel_requested"
            @click="openCancel"
            ><Square :size="14" />{{
              selected.cancel_requested ? '等待取消确认' : '取消训练'
            }}</NButton
          ><NButton v-else :disabled="project.archived" @click="create(selected)"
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
        此处显示最近完成轮次的验证指标；模型版本记录 best.pt
        的最终验证指标。不同验证集的结果不能直接比较。
      </p>
      <details class="training-log" open>
        <summary>训练日志</summary>
        <pre>{{ selected.log_tail || '等待训练端输出日志…' }}</pre>
      </details>
    </section>
    <section class="training-models">
      <header class="panel-heading">
        <div>
          <h2>模型版本</h2>
          <p>仅展示训练成功且文件校验通过的结果，可下载或用于后续迭代。</p>
        </div>
      </header>
      <p v-if="!models.length" class="muted">训练完成后，模型版本会出现在这里。</p>
      <NTable v-else :single-line="false" size="small"
        ><thead>
          <tr>
            <th>模型名称</th>
            <th>mAP50</th>
            <th>mAP50–95</th>
            <th>文件大小</th>
            <th>创建日期</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="model in models" :key="model.id">
            <td>{{ model.name }}</td>
            <td>
              {{
                model.metrics['metrics/mAP50(B)'] === undefined
                  ? '—'
                  : (model.metrics['metrics/mAP50(B)']! * 100).toFixed(1) + '%'
              }}
            </td>
            <td>
              {{
                model.metrics['metrics/mAP50-95(B)'] === undefined
                  ? '—'
                  : (model.metrics['metrics/mAP50-95(B)']! * 100).toFixed(1) + '%'
              }}
            </td>
            <td>{{ (model.size_bytes / 1024 ** 2).toFixed(1) }} MB</td>
            <td>{{ dateLabel(model.created_at) }}</td>
            <td>
              <div class="model-version-actions">
                <NButton tag="a" :href="`/api${base}/models/${model.id}/download`"
                  ><Download :size="14" />下载 best.pt</NButton
                >
                <RouterLink :to="`/projects/${project.id}/validation?model=${model.id}`"
                  >验证模型</RouterLink
                >
                <NButton @click="exporting = model">导出 ONNX</NButton>
              </div>
            </td>
          </tr>
        </tbody></NTable
      >
      <PagePagination
        v-if="modelTotal"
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
    <TrainingCreateDialog
      v-if="creating"
      :project-id="project.id"
      :dataset-id="datasetId"
      :retry="retry"
      @close="creating = false"
      @created="created"
    />
    <ModelExportDialog
      v-if="exporting"
      :project="project"
      :model="exporting"
      @close="exporting = null"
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
.model-version-actions {
  display: flex;
  align-items: center;
  gap: 10px;
  white-space: nowrap;
}
</style>
