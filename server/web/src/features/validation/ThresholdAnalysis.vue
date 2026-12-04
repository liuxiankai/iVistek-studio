<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { NAlert, NButton, NInputNumber, NSelect, NTable } from 'naive-ui'
import { ChartNoAxesCombined, Play, RefreshCw, SlidersHorizontal } from '@lucide/vue'
import AppDialog from '../../components/AppDialog.vue'
import PagePagination from '../../components/PagePagination.vue'
import { request, message } from '../../lib/http'
import { projectPath, imageUrl } from '../projects/api'
import { finished, percent, validationStates, type ValidationRun, type Comparison } from './api'
import ComparisonImageDialog from './ComparisonImageDialog.vue'
const props = defineProps<{ projectId: string; run: ValidationRun; editable: boolean }>()
const emit = defineEmits<{ close: [] }>()
type ThresholdRun = ValidationRun & { reason: string }
interface Analysis {
  source: ValidationRun
  reference: ValidationRun
  items: ThresholdRun[]
  total: number
  truncated: boolean
}
const data = ref<Analysis | null>(null),
  error = ref(''),
  actionError = ref(''),
  busy = ref(false),
  loading = ref(false)
const confidence = ref<number | null>(0.4),
  sweepId = ref(crypto.randomUUID()),
  singleId = ref(crypto.randomUUID())
const candidate = ref(''),
  comparison = ref<Comparison | null>(null),
  comparisonError = ref(''),
  comparing = ref(false)
const kind = ref('changed'),
  page = ref(1),
  pageSize = ref(24),
  imageId = ref('')
const imageIndex = computed(
  () => comparison.value?.images.items.findIndex((item) => item.image_id === imageId.value) ?? -1,
)
function navigate(offset: number) {
  const item = comparison.value?.images.items[imageIndex.value + offset]
  if (item) imageId.value = item.image_id
}
const cancelling = ref('')
const base = `${projectPath(props.projectId)}/validations/${props.run.id}`
const controller = new AbortController()
let timer: ReturnType<typeof setTimeout> | undefined,
  sequence = 0
const root = computed(() => data.value?.source ?? props.run)
const points = computed(() =>
  [...new Set([0.1, 0.25, 0.4, 0.6, root.value.options.confidence])].sort((a, b) => a - b),
)
const curve = computed(() => {
  const eligible = (data.value?.items ?? []).filter(
    (run) => !run.reason && run.state === 'succeeded',
  )
  const reference = data.value?.reference
  if (reference?.context.runtime && Object.keys(reference.context.runtime).length)
    eligible.push({ ...reference, reason: '' })
  const byConfidence = new Map<number, ThresholdRun>()
  for (const run of eligible)
    if (!byConfidence.has(run.options.confidence)) byConfidence.set(run.options.confidence, run)
  return [...byConfidence.values()].sort((a, b) => a.options.confidence - b.options.confidence)
})
const series = [
  { key: 'precision', label: '精确率', color: '#2563eb' },
  { key: 'recall', label: '召回率', color: '#d97706' },
  { key: 'f1', label: 'F1', color: '#7c3aed' },
] as const
function path(key: 'precision' | 'recall' | 'f1') {
  let valid = false
  return curve.value
    .map((run) => {
      const value = run.report[key]
      if (value === null) {
        valid = false
        return ''
      }
      const point = `${valid ? 'L' : 'M'}${50 + run.options.confidence * 690},${190 - value * 165}`
      valid = true
      return point
    })
    .join(' ')
}
watch(confidence, () => {
  singleId.value = crypto.randomUUID()
})
async function load() {
  if (loading.value) return
  loading.value = true
  try {
    data.value = await request<Analysis>(`${base}/thresholds`, { signal: controller.signal })
    error.value = ''
  } catch (cause) {
    if (!controller.signal.aborted) error.value = message(cause)
  } finally {
    loading.value = false
  }
}
async function create(sweep: boolean) {
  if (busy.value || (!sweep && confidence.value === null)) return
  busy.value = true
  actionError.value = ''
  try {
    await request(`${base}/${sweep ? 'threshold-sweep' : 'thresholds'}`, {
      method: 'POST',
      body: JSON.stringify(
        sweep
          ? { request_id: sweepId.value }
          : { request_id: singleId.value, confidence: confidence.value },
      ),
      signal: controller.signal,
    })
    if (sweep) sweepId.value = crypto.randomUUID()
    else singleId.value = crypto.randomUUID()
    await load()
  } catch (cause) {
    if (!controller.signal.aborted) actionError.value = message(cause)
  } finally {
    busy.value = false
  }
}
async function cancel(run: ValidationRun) {
  if (cancelling.value) return
  cancelling.value = run.id
  try {
    await request(`${projectPath(props.projectId)}/validations/${run.id}/cancel`, {
      method: 'POST',
      signal: controller.signal,
    })
    await load()
  } catch (cause) {
    if (!controller.signal.aborted) actionError.value = message(cause)
  } finally {
    cancelling.value = ''
  }
}
async function compare(id = candidate.value) {
  const reference = data.value?.reference
  if (!reference || id === reference.id) return
  candidate.value = id
  imageId.value = ''
  comparison.value = null
  const current = ++sequence
  comparing.value = true
  try {
    const query = new URLSearchParams({
      candidate: id,
      baseline: reference.id,
      kind: kind.value,
      page: String(page.value),
      page_size: String(pageSize.value),
    })
    const result = await request<Comparison>(`${base}/threshold-comparison?${query}`, {
      signal: controller.signal,
    })
    if (current === sequence) {
      comparison.value = result
      comparisonError.value = ''
    }
  } catch (cause) {
    if (current === sequence && !controller.signal.aborted) comparisonError.value = message(cause)
  } finally {
    if (current === sequence) comparing.value = false
  }
}
function select(run: ValidationRun) {
  page.value = 1
  void compare(run.id)
}
function resize(size: number) {
  pageSize.value = size
  changePage(1)
}
function changePage(value: number) {
  page.value = value
  void compare()
}
function filter() {
  page.value = 1
  void compare()
}
function schedule() {
  timer = setTimeout(async () => {
    if (!document.hidden) await load()
    if (!controller.signal.aborted) schedule()
  }, 4000)
}
function delta(value: number) {
  return `${value > 0 ? '+' : ''}${value}`
}
onMounted(async () => {
  await load()
  schedule()
})
onUnmounted(() => {
  controller.abort()
  clearTimeout(timer)
  ++sequence
})
</script>
<template>
  <AppDialog title="阈值分析" class="threshold-dialog" wide :busy="busy" @close="emit('close')">
    <div class="dialog-body threshold-body">
      <header class="analysis-heading">
        <div>
          <h3>{{ root.context.model_name }}</h3>
          <p>
            {{ root.context.dataset_name }}
            <span class="split-label">{{
              root.options.split === 'val' ? '验证集' : '测试集'
            }}</span>
          </p>
        </div>
        <NButton quaternary :loading="loading" @click="load"
          ><template #icon><RefreshCw :size="15" /></template>刷新结果</NButton
        >
      </header>
      <NAlert v-if="root.options.split === 'test'" type="warning" :show-icon="false"
        >在测试集上反复选择阈值会影响独立验收。建议日常调参使用验证集，选定方案后再用独立测试集验收。</NAlert
      >
      <div class="analysis-layout">
        <aside class="analysis-controls">
          <h4><SlidersHorizontal :size="16" />分析设置</h4>
          <dl class="analysis-settings">
            <div>
              <dt>对照阈值</dt>
              <dd>{{ root.options.confidence }}</dd>
            </div>
            <div>
              <dt>输入尺寸</dt>
              <dd>{{ root.options.image_size }}</dd>
            </div>
            <div>
              <dt>匹配 IoU</dt>
              <dd>{{ root.options.match_iou }}</dd>
            </div>
          </dl>
          <div class="threshold-create">
            <h5>常用阈值</h5>
            <div class="threshold-points">
              <span
                v-for="point in points"
                :key="point"
                :class="{ original: point === root.options.confidence }"
                >{{ point }}</span
              >
            </div>
            <NButton
              type="primary"
              block
              :disabled="!editable || busy"
              :loading="busy"
              @click="create(true)"
              >运行常用阈值（{{ points.length }} 次）</NButton
            >
            <p>每个阈值独立重新推理，可逐项取消。</p>
          </div>
          <div class="threshold-custom">
            <label for="threshold-confidence">自定义阈值</label>
            <div class="custom-input">
              <NInputNumber
                v-model:value="confidence"
                :input-props="{ id: 'threshold-confidence' }"
                aria-label="分析置信度"
                :min="0.001"
                :max="1"
                :step="0.05"
                :precision="3"
                :disabled="busy"
              /><NButton
                :disabled="!editable || busy || confidence === null"
                aria-label="添加单个阈值验证"
                @click="create(false)"
                ><template #icon><Play :size="14" /></template>运行</NButton
              >
            </div>
          </div>
          <p v-if="!Object.keys(root.context.runtime ?? {}).length" class="legacy-note">
            旧报告缺少运行口径。运行常用阈值会同时重测原阈值，建立对照。
          </p>
          <details class="analysis-help">
            <summary>如何判断结果</summary>
            <p>先比较漏检与误检，再打开图片确认变化。最高 F1 不一定符合关键类别的检测要求。</p>
            <p>
              连线只连接已完成且口径一致的测量点。相同阈值采用最近完成的结果，全部任务保留在列表中。
            </p>
          </details>
        </aside>
        <section class="analysis-results" aria-label="分析结果">
          <NAlert v-if="error" type="error" :show-icon="false" role="alert"
            >{{ error }}。结果加载失败，请点击“刷新结果”，无需重新提交任务。</NAlert
          >
          <NAlert v-if="actionError" type="error" :show-icon="false" role="alert"
            >{{ actionError }}。操作失败可使用原按钮重试，已创建的任务会保留。</NAlert
          >
          <p v-if="data?.truncated" class="muted">
            仅展示最近 100 条阈值记录，共 {{ data.total }} 条；完整报告可在验证列表查看。
          </p>
          <NAlert
            v-if="curve.some((experiment) => (experiment.context.limited_images ?? 0) > 0)"
            type="warning"
            :show-icon="false"
            >部分阈值达到每图 1000
            个预测上限，曲线和数量可能受截断影响，不能据此直接选择阈值。</NAlert
          >
          <div v-if="curve.length" class="threshold-overview">
            <article class="threshold-chart">
              <div class="chart-heading">
                <h4>阈值与验证表现</h4>
                <div class="threshold-legend">
                  <span v-for="line in series" :key="line.key"
                    ><i :style="{ background: line.color }" />{{ line.label }}</span
                  >
                </div>
              </div>
              <svg viewBox="0 0 780 225" role="img" aria-label="置信度与精确率召回率F1曲线">
                <g v-for="tick in [0, 0.5, 1]" :key="tick">
                  <line
                    x1="50"
                    x2="740"
                    :y1="190 - tick * 165"
                    :y2="190 - tick * 165"
                    stroke="var(--border)"
                  />
                  <text x="42" :y="194 - tick * 165" text-anchor="end">{{ tick * 100 }}%</text>
                  <text :x="50 + tick * 690" y="215" text-anchor="middle">{{ tick }}</text>
                </g>
                <g v-for="line in series" :key="line.key">
                  <path :d="path(line.key)" :stroke="line.color" stroke-width="2" fill="none" />
                  <template v-for="experiment in curve" :key="experiment.id">
                    <circle
                      v-if="experiment.report[line.key] !== null"
                      :cx="50 + experiment.options.confidence * 690"
                      :cy="190 - experiment.report[line.key]! * 165"
                      r="4"
                      :fill="line.color"
                    >
                      <title>
                        阈值 {{ experiment.options.confidence }}：{{ line.label }}
                        {{ percent(experiment.report[line.key]) }}
                      </title>
                    </circle>
                  </template>
                </g>
              </svg>
              <p class="chart-caption">
                {{ curve.length }} 个已验证阈值 <span>横轴：置信度阈值</span>
              </p>
            </article>
          </div>
          <div v-else class="analysis-empty">
            <div class="empty-icon"><ChartNoAxesCombined :size="30" :stroke-width="1.5" /></div>
            <h3>{{ data?.items.length ? '等待验证结果' : '从一组阈值开始分析' }}</h3>
            <p>
              {{
                data?.items.length
                  ? '任务完成后，自动展示可比较的曲线和结果。'
                  : '运行左侧常用阈值，查看精确率与召回率的取舍。'
              }}
            </p>
            <span>保留原报告与标注，不修改部署参数</span>
          </div>
          <section v-if="data?.items.length" class="experiment-section">
            <div class="section-heading">
              <h4>
                验证记录 <span>{{ data.items.length }}</span>
              </h4>
              <span>选择结果，查看变化图片</span>
            </div>
            <div class="experiment-table">
              <NTable size="small" :single-line="true"
                ><thead>
                  <tr>
                    <th>阈值</th>
                    <th>状态 / 进度</th>
                    <th>精确率</th>
                    <th>召回率</th>
                    <th>F1</th>
                    <th>误检 / 漏检</th>
                    <th>操作</th>
                  </tr>
                </thead>
                <tbody>
                  <tr
                    v-for="experiment in data.items"
                    :key="experiment.id"
                    :class="{ 'threshold-selected': candidate === experiment.id }"
                  >
                    <td>
                      {{ experiment.options.confidence
                      }}<small v-if="experiment.id === data.reference.id">对照</small>
                    </td>
                    <td>
                      {{ validationStates[experiment.state] }} · {{ experiment.completed }}/{{
                        experiment.total
                      }}<small v-if="experiment.error">{{ experiment.error }}</small
                      ><small v-if="experiment.context.limited_images"
                        >{{ experiment.context.limited_images }} 张达到预测上限</small
                      >
                    </td>
                    <td>
                      {{
                        experiment.state === 'succeeded'
                          ? percent(experiment.report.precision)
                          : '—'
                      }}
                    </td>
                    <td>
                      {{
                        experiment.state === 'succeeded' ? percent(experiment.report.recall) : '—'
                      }}
                    </td>
                    <td>
                      {{ experiment.state === 'succeeded' ? percent(experiment.report.f1) : '—' }}
                    </td>
                    <td>
                      {{
                        experiment.state === 'succeeded'
                          ? `${experiment.report.fp} / ${experiment.report.fn}`
                          : '—'
                      }}
                    </td>
                    <td>
                      <NButton
                        v-if="!finished.has(experiment.state)"
                        size="small"
                        :disabled="!!cancelling || experiment.cancel_requested"
                        @click="cancel(experiment)"
                        >{{ experiment.cancel_requested ? '等待取消' : '取消' }}</NButton
                      ><NButton
                        v-else-if="experiment.id !== data.reference.id"
                        size="small"
                        :disabled="!!experiment.reason"
                        @click="select(experiment)"
                        >查看变化图片</NButton
                      ><small v-if="experiment.reason">{{ experiment.reason }}</small>
                    </td>
                  </tr>
                </tbody></NTable
              >
            </div>
          </section>
          <p v-else class="empty-status">
            {{
              loading
                ? '正在加载分析记录…'
                : error
                  ? '分析记录加载失败，请刷新重试。'
                  : '尚无阈值分析任务。运行后会自动更新进度。'
            }}
          </p>
          <NAlert v-if="comparisonError" type="warning" :show-icon="false">{{
            comparisonError
          }}</NAlert>
          <p v-if="comparing" class="muted">正在核对同图结果…</p>
          <section v-if="comparison" class="threshold-changes">
            <header class="panel-heading">
              <div>
                <h4>
                  阈值 {{ comparison.baseline.options.confidence }} →
                  {{ comparison.candidate.options.confidence }}
                </h4>
                <p>
                  误检 {{ delta(comparison.candidate.report.fp - comparison.baseline.report.fp) }} ·
                  漏检 {{ delta(comparison.candidate.report.fn - comparison.baseline.report.fn) }} ·
                  下方按每张图片的数量变化筛选
                </p>
              </div>
              <NSelect
                v-model:value="kind"
                aria-label="阈值变化筛选"
                style="width: 220px"
                :options="[
                  { value: 'changed', label: '误检漏检数量有变化' },
                  { value: 'fp_less', label: '误检减少的图片' },
                  { value: 'fn_more', label: '漏检增加的图片' },
                  { value: 'all', label: '全部图片' },
                ]"
                @update:value="filter"
              />
            </header>
            <NAlert
              v-for="warning in comparison.warnings"
              :key="warning"
              type="warning"
              :show-icon="false"
              >{{ warning }}</NAlert
            >
            <div class="threshold-images">
              <button
                v-for="item in comparison.images.items"
                :key="item.image_id"
                type="button"
                :aria-label="`查看阈值变化 ${item.filename}`"
                @click="imageId = item.image_id"
              >
                <img
                  :src="imageUrl(projectId, item.image_id, 'thumbnail')"
                  alt=""
                  loading="lazy"
                /><strong>{{ item.filename }}</strong
                ><span>误检 {{ item.baseline.fp }} → {{ item.candidate.fp }}</span
                ><span>漏检 {{ item.baseline.fn }} → {{ item.candidate.fn }}</span>
              </button>
            </div>
            <p v-if="!comparison.images.total" class="muted">
              此条件下没有图片。数量不变不代表预测位置完全相同。
            </p>
            <PagePagination
              :page="page"
              :page-size="pageSize"
              :total="comparison.images.total"
              :busy="comparing"
              @change="changePage"
              @size-change="resize"
            />
          </section>
        </section>
      </div>
    </div>
  </AppDialog>
  <ComparisonImageDialog
    v-if="comparison && imageId"
    :project-id="projectId"
    :comparison="comparison"
    :image-id="imageId"
    :previous="imageIndex > 0"
    :next="imageIndex >= 0 && imageIndex + 1 < comparison.images.items.length"
    threshold-mode
    @navigate="navigate"
    @close="imageId = ''"
  />
</template>
<style scoped>
:global(.app-dialog.threshold-dialog) {
  width: min(1280px, calc(100vw - 64px));
}
.threshold-body {
  padding: 0;
}
.analysis-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 20px 28px;
  border-bottom: 1px solid var(--border);
}
.analysis-heading h3 {
  margin: 0 0 6px;
  font-size: 18px;
  font-weight: 600;
}
.analysis-heading p {
  margin: 0;
  color: var(--muted);
  font-size: 13px;
}
.split-label {
  display: inline-block;
  margin-left: 10px;
  padding: 1px 7px;
  border: 1px solid var(--border);
  border-radius: 4px;
  font-size: 11px;
}
.analysis-layout {
  display: grid;
  grid-template-columns: 254px minmax(0, 1fr);
  align-items: stretch;
}
.analysis-controls {
  padding: 24px 22px;
  background: var(--surface-soft);
  border-right: 1px solid var(--border);
}
h4 {
  margin: 0;
  font-size: 14px;
  font-weight: 600;
}
.analysis-controls h4 {
  display: flex;
  align-items: center;
  gap: 8px;
}
.analysis-settings {
  margin: 20px 0 24px;
  display: grid;
  gap: 12px;
}
.analysis-settings div {
  display: flex;
  justify-content: space-between;
  font-size: 12px;
}
.analysis-settings dt {
  color: var(--muted);
}
.analysis-settings dd {
  margin: 0;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}
.threshold-create {
  padding-top: 20px;
  border-top: 1px solid var(--border);
}
h5,
.threshold-custom label {
  display: block;
  margin: 0 0 10px;
  font-size: 12px;
  font-weight: 600;
}
.threshold-points {
  display: flex;
  gap: 5px;
  margin: 0 0 14px;
}
.threshold-points span {
  padding: 3px 8px;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 4px;
  font-size: 12px;
  font-variant-numeric: tabular-nums;
}
.threshold-points .original {
  color: var(--accent);
  border-color: var(--accent-border);
  background: var(--accent-soft);
}
.threshold-create p,
.legacy-note,
.analysis-help p {
  font-size: 12px;
  color: var(--muted);
  line-height: 1.8;
}
.threshold-create p {
  margin: 8px 0 0;
}
.threshold-custom {
  margin: 24px 0 0;
}
.custom-input {
  display: flex;
  gap: 8px;
}
.custom-input .n-input-number {
  width: 126px;
}
.legacy-note {
  margin: 22px 0 0;
  padding-left: 10px;
  border-left: 2px solid var(--accent-border);
}
.analysis-help {
  margin-top: 24px;
  padding-top: 18px;
  border-top: 1px solid var(--border);
  font-size: 12px;
}
.analysis-help summary {
  cursor: pointer;
  color: var(--text-secondary);
}
.analysis-results {
  min-width: 0;
  padding: 24px;
}
.analysis-results > .n-alert {
  margin-bottom: 16px;
}
.analysis-empty {
  min-height: 310px;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  text-align: center;
}
.empty-icon {
  display: grid;
  place-items: center;
  width: 62px;
  height: 62px;
  border-radius: 16px;
  background: var(--accent-soft);
  color: var(--accent);
  margin-bottom: 18px;
}
.analysis-empty h3 {
  font-size: 18px;
  margin: 0 0 10px;
  font-weight: 600;
}
.analysis-empty p {
  font-size: 13px;
  margin: 0 0 8px;
  color: var(--text-secondary);
}
.analysis-empty > span,
.empty-status {
  font-size: 12px;
  color: var(--muted);
}
.empty-status {
  margin: 0;
  padding: 14px 0 0;
  border-top: 1px solid var(--border);
  text-align: center;
}
.threshold-chart {
  padding: 0 0 18px;
}
.chart-heading,
.section-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 12px;
}
.threshold-chart svg {
  width: 100%;
  max-height: 240px;
  display: block;
}
.threshold-chart text {
  fill: var(--muted);
  font-size: 11px;
}
.chart-caption {
  display: flex;
  justify-content: space-between;
  margin: 4px 0 0;
  font-size: 11px;
  color: var(--muted);
}
.threshold-legend {
  display: flex;
  gap: 16px;
  font-size: 11px;
  color: var(--text-secondary);
}
.threshold-legend i {
  display: inline-block;
  width: 7px;
  height: 7px;
  border-radius: 50%;
  margin-right: 5px;
}
.experiment-section {
  border-top: 1px solid var(--border);
  padding-top: 18px;
}
.section-heading > span {
  font-size: 12px;
  color: var(--muted);
}
.section-heading h4 span {
  margin-left: 5px;
  color: var(--muted);
  font-weight: 400;
  font-size: 12px;
}
.experiment-table {
  max-height: 310px;
  overflow: auto;
  border: 1px solid var(--border);
  border-radius: 8px;
}
.experiment-table .n-table {
  font-size: 12px;
  font-variant-numeric: tabular-nums;
}
.experiment-table :deep(th) {
  position: sticky;
  top: 0;
  z-index: 1;
  white-space: nowrap;
}
.experiment-table :deep(td) {
  padding: 12px;
}
small {
  display: block;
  color: var(--muted);
  font-size: 11px;
  max-width: 220px;
}
.threshold-selected td {
  background: var(--accent-soft);
}
.threshold-selected td:first-child {
  box-shadow: inset 3px 0 var(--accent);
}
.threshold-changes {
  margin-top: 24px;
  padding-top: 20px;
  border-top: 1px solid var(--border);
}
.threshold-changes .panel-heading {
  align-items: center;
}
.threshold-changes .panel-heading p {
  font-size: 12px;
  margin: 6px 0 0;
}
.threshold-images {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
  margin-top: 16px;
}
.threshold-images button {
  background: var(--surface);
  color: var(--text);
  border: 1px solid var(--border);
  border-radius: 8px;
  overflow: hidden;
  text-align: left;
  cursor: pointer;
  padding: 0 0 12px;
  transition:
    border-color 150ms,
    box-shadow 150ms;
}
.threshold-images button:hover {
  border-color: var(--accent);
  box-shadow: 0 3px 10px #0000000a;
}
.threshold-images button:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}
.threshold-images img {
  width: 100%;
  height: 138px;
  object-fit: contain;
  background: var(--surface-variant);
}
.threshold-images strong,
.threshold-images span {
  display: block;
  margin: 6px 12px 0;
  font-size: 12px;
  overflow-wrap: anywhere;
}
.threshold-images span {
  color: var(--text-secondary);
  font-variant-numeric: tabular-nums;
}
</style>
