<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref } from 'vue'
import { NAlert, NButton, NSelect, NTable } from 'naive-ui'
import type { TrainingOptions } from '../training/api'
import AppDialog from '../../components/AppDialog.vue'
import PagePagination from '../../components/PagePagination.vue'
import { request, message } from '../../lib/http'
import { categoryLabel, imageUrl, projectPath, type Page } from '../projects/api'
import ComparisonImageDialog from './ComparisonImageDialog.vue'
import ReviewedComparisonPanel from './ReviewedComparisonPanel.vue'
import NewIssueReviews from './NewIssueReviews.vue'
import { percent, type Comparison, type ValidationRun, type Metrics } from './api'
const props = defineProps<{ projectId: string; run: ValidationRun; editable: boolean }>()
const emit = defineEmits<{ close: []; prepare: [reference?: ValidationRun] }>()
const candidates = ref<(ValidationRun & { reason: string })[]>([]),
  candidatePage = ref(0),
  candidateTotal = ref(0),
  baseline = ref<string | null>(null)
const result = ref<Comparison | null>(null),
  loading = ref(false),
  candidatesLoading = ref(false),
  error = ref(''),
  kind = ref('all'),
  page = ref(1),
  pageSize = ref(24),
  openedImage = ref('')
type ErrorCount = 'fp' | 'fn'
const drill = ref<{
  id: string
  label: string
  metric: ErrorCount
  direction: 'more' | 'less'
} | null>(null)
const samples = ref<HTMLElement>()
type Scope = 'all' | 'reviewed' | 'new_issues'
const scope = ref<Scope>('all')
function selectScope(value: Scope) {
  if (scope.value === value) return
  const reload = scope.value === 'new_issues' || value === 'new_issues'
  scope.value = value
  if (reload) filterChanged()
}
const showAllClasses = ref(false)
const classRows = computed(() => {
  if (!result.value) return []
  const base = new Map(result.value.baseline.report.categories.map((item) => [item.id, item]))
  return result.value.candidate.report.categories
    .flatMap((item) => {
      const old = base.get(item.id)
      return old ? [{ item, old, fp: item.fp - old.fp, fn: item.fn - old.fn }] : []
    })
    .sort(
      (a, b) =>
        Math.max(0, b.fp, b.fn) - Math.max(0, a.fp, a.fn) ||
        Math.abs(b.fp) + Math.abs(b.fn) - Math.abs(a.fp) - Math.abs(a.fn) ||
        a.item.name.localeCompare(b.item.name),
    )
})
const changedClasses = computed(() => classRows.value.filter((row) => row.fp || row.fn))
const errorCounts = ['fp', 'fn'] as const
const drillLabel = computed(() =>
  drill.value
    ? drill.value.label +
      ' · ' +
      (drill.value.metric === 'fp' ? '误检' : '漏检') +
      (drill.value.direction === 'more' ? '增加' : '减少')
    : '',
)
async function showSamples(id: string, label: string, metric: ErrorCount, difference: number) {
  drill.value = { id, label, metric, direction: difference > 0 ? 'more' : 'less' }
  kind.value = 'all'
  page.value = 1
  await compare()
  await nextTick()
  samples.value?.scrollIntoView({ block: 'start' })
}
function resetSamples() {
  drill.value = null
  filterChanged()
}
function changeBaseline() {
  showAllClasses.value = false
  kind.value = 'all'
  resetSamples()
}
const reference = computed(() => candidates.value.find((item) => item.id === baseline.value))
const controller = new AbortController()
let sequence = 0
const index = computed(
  () => result.value?.images.items.findIndex((item) => item.image_id === openedImage.value) ?? -1,
)
const parameters: { key: keyof TrainingOptions; label: string }[] = [
  { key: 'preset', label: '预训练模型（空值表示项目模型微调）' },
  { key: 'base_model_id', label: '微调来源模型' },
  { key: 'dataset_id', label: '训练数据集版本' },
  { key: 'epochs', label: '计划轮数' },
  { key: 'image_size', label: '训练输入尺寸' },
  { key: 'batch', label: '批大小' },
  { key: 'seed', label: '随机种子' },
  { key: 'device', label: '请求设备' },
  { key: 'amp', label: '请求混合精度' },
]
const metrics: { key: keyof Metrics; name: string; ratio: boolean }[] = [
  { key: 'precision', name: '精确率', ratio: true },
  { key: 'recall', name: '召回率', ratio: true },
  { key: 'f1', name: 'F1', ratio: true },
  { key: 'fp', name: '误检目标', ratio: false },
  { key: 'fn', name: '漏检目标', ratio: false },
]
function delta(current: number | null, previous: number | null, ratio = false) {
  if (current === null || previous === null) return '—'
  const diff = (current - previous) * (ratio ? 100 : 1)
  return `${diff > 0 ? '+' : ''}${ratio ? diff.toFixed(1) : diff}${ratio ? ' 个百分点' : ''}`
}
async function more() {
  if (candidatesLoading.value) return
  candidatesLoading.value = true
  error.value = ''
  try {
    const value = await request<Page<ValidationRun & { reason: string }>>(
      `${projectPath(props.projectId)}/validations/${props.run.id}/comparison-candidates?page=${candidatePage.value + 1}`,
      { signal: controller.signal },
    )
    candidates.value = [
      ...new Map([...candidates.value, ...value.items].map((item) => [item.id, item])).values(),
    ]
    candidateTotal.value = value.total
    candidatePage.value++
    if (!baseline.value) {
      baseline.value = candidates.value.find((item) => !item.reason)?.id ?? null
      if (baseline.value) await compare()
    }
  } catch (cause) {
    if (!controller.signal.aborted) error.value = message(cause)
  } finally {
    candidatesLoading.value = false
  }
}
async function compare() {
  const current = ++sequence
  if (!baseline.value || reference.value?.reason) {
    result.value = null
    error.value = ''
    loading.value = false
    return
  }
  loading.value = true
  error.value = ''
  if (result.value?.baseline.id !== baseline.value) result.value = null
  try {
    const query = new URLSearchParams({
      baseline: baseline.value,
      page: String(page.value),
      page_size: String(pageSize.value),
      kind: scope.value === 'new_issues' ? 'new_issues' : kind.value,
    })
    if (drill.value && scope.value !== 'new_issues') {
      query.set('category', drill.value.id)
      query.set('change', drill.value.metric + '_' + drill.value.direction)
    }
    const value = await request<Comparison>(
      `${projectPath(props.projectId)}/validations/${props.run.id}/comparison?${query}`,
      { signal: controller.signal },
    )
    if (current === sequence) result.value = value
  } catch (cause) {
    if (current === sequence && !controller.signal.aborted) error.value = message(cause)
  } finally {
    if (current === sequence) loading.value = false
  }
}
async function navigate(offset: number) {
  if (!result.value) return
  const next = result.value.images.items[index.value + offset]
  if (next) openedImage.value = next.image_id
}
function filterChanged() {
  page.value = 1
  openedImage.value = ''
  void compare()
}
function changePage(value: number) {
  page.value = value
  void compare()
}
onMounted(more)
onUnmounted(() => {
  controller.abort()
  ++sequence
})
</script>
<template>
  <AppDialog title="模型版本对比" class="comparison-dialog" wide @close="emit('close')"
    ><div class="dialog-body">
      <div class="comparison-pair">
        <label class="field"
          ><span>基准模型 · 验证记录</span
          ><NSelect
            v-model:value="baseline"
            aria-label="基准验证记录"
            :options="
              candidates.map((item) => ({
                value: item.id,
                label: `${item.name} · ${item.context.model_name}${item.reason ? `（${item.reason}）` : ''}`,
                disabled:
                  item.model_id === run.model_id ||
                  item.state !== 'succeeded' ||
                  item.completed !== item.total,
              }))
            "
            :loading="candidatesLoading"
            placeholder="选择可比较的验证记录"
            @update:value="changeBaseline"
        /></label>
        <div class="field">
          <span>当前模型 · 验证记录</span><strong>{{ run.context.model_name }}</strong
          ><small>{{ run.name }}</small>
        </div>
      </div>
      <header class="panel-heading comparison-conditions">
        <p>
          {{ run.context.dataset_name }} · {{ run.options.split === 'val' ? '验证集' : '测试集' }} ·
          置信度 {{ run.options.confidence }} · 匹配 IoU {{ run.options.match_iou }} · 输入
          {{ run.options.image_size }} px
        </p>
        <NButton size="small" :disabled="!editable" @click="emit('prepare')"
          >同条件验证其他模型</NButton
        >
      </header>
      <NButton
        v-if="candidatePage * 20 < candidateTotal"
        size="small"
        :loading="candidatesLoading"
        @click="more"
        >加载更多验证记录</NButton
      >
      <p
        v-if="!reference?.reason && !candidatesLoading && !candidates.some((item) => !item.reason)"
        class="muted"
      >
        当前列表暂无满足条件的基准。可加载更多记录，或按当前条件验证另一个模型。
      </p>
      <NAlert v-if="error" type="error" :show-icon="false" role="alert"
        >{{ error }}
        <NButton size="tiny" @click="baseline ? compare() : more()">重试加载</NButton></NAlert
      >
      <NAlert v-if="reference?.reason" type="warning" :show-icon="false">
        {{ reference.reason }}
        <NButton v-if="editable" size="small" @click="emit('prepare', reference)"
          >按基准条件验证当前模型</NButton
        >
      </NAlert>
      <p v-if="loading" class="muted">正在比较验证结果…</p>
      <template v-if="result">
        <details v-if="result.warnings.length" class="comparison-notes">
          <summary>评估提示（{{ result.warnings.length }}）</summary>
          <NAlert
            v-for="warning in result.warnings"
            :key="warning"
            type="warning"
            :show-icon="false"
            class="feedback"
            >{{ warning }}</NAlert
          >
        </details>
        <nav class="comparison-views" aria-label="模型对比范围">
          <button type="button" :aria-pressed="scope === 'all'" @click="selectScope('all')">
            整体验证
          </button>
          <button
            type="button"
            :aria-pressed="scope === 'reviewed'"
            @click="selectScope('reviewed')"
          >
            标注无误样本
          </button>
          <button
            type="button"
            :aria-pressed="scope === 'new_issues'"
            @click="selectScope('new_issues')"
          >
            新增问题图片
            <span v-if="result.changes.new_issues !== undefined">{{
              result.changes.new_issues
            }}</span>
          </button>
        </nav>
        <ReviewedComparisonPanel
          v-if="scope === 'reviewed'"
          :key="result.baseline.id"
          :project-id="projectId"
          :comparison="result"
          @close="emit('close')"
        />
        <template v-else-if="!loading && !error">
          <div v-if="scope === 'all'" class="comparison-metrics">
            <div v-for="metric in metrics" :key="metric.key">
              <span>{{ metric.name }}</span
              ><strong>{{
                metric.ratio
                  ? percent(result.candidate.report[metric.key])
                  : result.candidate.report[metric.key]
              }}</strong
              ><small
                >基准
                {{
                  metric.ratio
                    ? percent(result.baseline.report[metric.key])
                    : result.baseline.report[metric.key]
                }}
                ·
                {{
                  delta(
                    result.candidate.report[metric.key],
                    result.baseline.report[metric.key],
                    metric.ratio,
                  )
                }}</small
              >
            </div>
          </div>
          <section v-if="scope === 'all'" aria-label="各类别变化" class="comparison-classes">
            <header class="panel-heading">
              <h3>各类别变化</h3>
              <NButton
                v-if="changedClasses.length < classRows.length"
                size="small"
                text
                @click="showAllClasses = !showAllClasses"
                >{{
                  showAllClasses ? '只看有变化的类别' : '查看全部类别（' + classRows.length + '）'
                }}</NButton
              >
            </header>
            <p v-if="!changedClasses.length" class="muted">各类别误检和漏检总数均无差异。</p>
            <NTable v-if="showAllClasses || changedClasses.length" size="small"
              ><thead>
                <tr>
                  <th>类别</th>
                  <th>精确率变化</th>
                  <th>召回率变化</th>
                  <th>误检变化</th>
                  <th>漏检变化</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="row in showAllClasses ? classRows : changedClasses" :key="row.item.id">
                  <td>{{ categoryLabel(row.item) }}</td>
                  <td>{{ delta(row.item.precision, row.old.precision, true) }}</td>
                  <td>{{ delta(row.item.recall, row.old.recall, true) }}</td>
                  <td v-for="key in errorCounts" :key="key">
                    <button
                      v-if="row[key]"
                      class="diff-link"
                      :class="row[key] > 0 ? 'increase' : 'decrease'"
                      :aria-label="
                        categoryLabel(row.item) +
                        ' ' +
                        (key === 'fp' ? '误检' : '漏检') +
                        (row[key] > 0 ? '增加' : '减少') +
                        '，查看图片'
                      "
                      @click="showSamples(row.item.id, categoryLabel(row.item), key, row[key])"
                    >
                      {{ delta(row.item[key], row.old[key]) }} ↗</button
                    ><span v-else>0</span>
                  </td>
                </tr>
              </tbody></NTable
            >
          </section>
          <NewIssueReviews
            v-if="scope === 'new_issues'"
            :key="result.baseline.id"
            :project-id="projectId"
            :run-id="run.id"
            :baseline-id="result.baseline.id"
            :total="result.images.total"
            :editable="editable"
            @close="emit('close')"
          />
          <header v-else ref="samples" class="panel-heading">
            <div>
              <h3>
                同图检查
                <span v-if="drill"> · {{ drillLabel }}（{{ result.images.total }} 张）</span>
              </h3>
              <p v-if="!drill">
                误检漏检均未增加且有改善 {{ result.changes.fewer }} 张 · 均未减少且有退步
                {{ result.changes.more }} 张 · 数量均持平
                {{ result.changes.equal }}
                张 · 有增有减
                {{ result.changes.tradeoff ?? 0 }}
                张。有增有减需按实际检测要求判断，数量持平不代表检测内容相同。
              </p>
            </div>
            <NButton v-if="drill" size="small" @click="resetSamples">清除类别筛选</NButton>
            <NSelect
              v-else
              v-model:value="kind"
              class="comparison-filter"
              aria-label="对比图片筛选"
              :options="[
                { value: 'all', label: '全部图片' },
                { value: 'more', label: '有退步且无改善' },
                { value: 'fewer', label: '有改善且无退步' },
                { value: 'equal', label: '误检漏检数量均持平' },
                { value: 'tradeoff', label: '误检漏检有增有减' },
              ]"
              @update:value="filterChanged"
            />
          </header>
          <div class="comparison-grid">
            <button
              v-for="item in result.images.items"
              :key="item.image_id"
              type="button"
              :aria-label="`对比 ${item.filename}`"
              @click="openedImage = item.image_id"
            >
              <img
                :src="imageUrl(projectId, item.image_id, 'thumbnail')"
                alt=""
                loading="lazy"
              /><strong>{{ item.filename }}</strong
              ><span>基准：误检 {{ item.baseline.fp }} · 漏检 {{ item.baseline.fn }}</span
              ><span>当前：误检 {{ item.candidate.fp }} · 漏检 {{ item.candidate.fn }}</span>
            </button>
          </div>
          <p v-if="!result.images.total" class="muted">
            {{ scope === 'new_issues' ? '本次对比没有新增问题图片。' : '当前条件下没有图片。' }}
          </p>
          <PagePagination
            v-if="scope !== 'new_issues' || result.images.total > 12"
            :page="page"
            :total="result.images.total"
            :page-size="pageSize"
            :busy="loading"
            @change="changePage"
            @size-change="
              ($event) => {
                pageSize = $event
                changePage(1)
              }
            "
          />
          <details v-if="scope === 'all' && result.experiments" class="comparison-classes">
            <summary>训练参数差异（评估使用上方固定条件）</summary>
            <NTable size="small"
              ><thead>
                <tr>
                  <th>参数</th>
                  <th>基准模型训练</th>
                  <th>当前模型训练</th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="parameter in parameters"
                  :key="parameter.key"
                  :class="{
                    'parameter-changed':
                      result.experiments.candidate?.options[parameter.key] !==
                      result.experiments.baseline?.options[parameter.key],
                  }"
                >
                  <td>{{ parameter.label }}</td>
                  <td>{{ result.experiments.baseline?.options[parameter.key] ?? '未记录' }}</td>
                  <td>{{ result.experiments.candidate?.options[parameter.key] ?? '未记录' }}</td>
                </tr>
              </tbody></NTable
            >
          </details>
        </template>
      </template>
    </div></AppDialog
  >
  <ComparisonImageDialog
    v-if="openedImage && result"
    :project-id="projectId"
    :comparison="result"
    :image-id="openedImage"
    :category-id="scope === 'all' ? drill?.id : undefined"
    :category-label="scope === 'all' ? drillLabel : '新增问题图片'"
    :previous="index > 0"
    :next="index >= 0 && index + 1 < result.images.items.length"
    @close="openedImage = ''"
    @navigate="navigate"
  />
</template>
<style scoped>
:global(.app-dialog.comparison-dialog) {
  width: min(1180px, calc(100vw - 48px));
}
.comparison-pair {
  display: grid;
  grid-template-columns: 1fr 1fr;
  align-items: start;
  gap: 20px;
}
.comparison-views {
  display: flex;
  gap: 22px;
  border-bottom: 1px solid var(--border);
  margin-top: 12px;
}
.comparison-views button {
  background: transparent;
  color: var(--muted);
  font: inherit;
  font-weight: 600;
  cursor: pointer;
  padding: 9px 2px;
  border: 0;
  border-bottom: 2px solid transparent;
  transition:
    color 150ms,
    border-color 150ms;
}
.comparison-views button[aria-pressed='true'] {
  color: var(--accent);
  border-color: var(--accent);
}
.comparison-pair .field {
  display: grid;
  align-content: start;
  gap: 4px;
  min-width: 0;
}
.comparison-pair .field > span {
  color: var(--muted);
  font-size: 12px;
}
.comparison-pair small {
  color: var(--muted);
}
.comparison-conditions {
  margin: 12px 0;
}
.parameter-changed {
  background: var(--surface-variant);
  font-weight: 600;
}
.comparison-metrics {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 12px;
  padding: 16px;
  margin-top: 16px;
  border-radius: 8px;
  background: var(--surface-soft);
}
.comparison-metrics strong,
.comparison-metrics small {
  display: block;
}
.comparison-metrics strong {
  font-size: 22px;
  font-variant-numeric: tabular-nums;
}
.comparison-metrics small {
  color: var(--muted);
}
.diff-link {
  font: inherit;
  font-weight: 600;
  cursor: pointer;
  border: 0;
  padding: 3px 7px;
  border-radius: 4px;
}
.diff-link.increase {
  color: var(--danger);
  background: var(--danger-soft);
}
.diff-link.decrease {
  color: var(--success);
  background: var(--success-soft);
}
.comparison-classes .panel-heading {
  margin-bottom: 8px;
}
.comparison-grid button {
  color: var(--text);
}
.comparison-grid strong {
  font-weight: 500;
}
.comparison-classes {
  margin: 18px 0;
}
.comparison-classes summary {
  cursor: pointer;
  margin-bottom: 10px;
}
.comparison-filter {
  width: 200px;
  flex-shrink: 0;
}
.comparison-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 14px;
}
.comparison-grid button {
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--surface);
  text-align: left;
  overflow: hidden;
  cursor: pointer;
  padding: 0 0 12px;
}
.comparison-grid button:hover {
  border-color: var(--accent);
}
.comparison-grid img {
  width: 100%;
  height: 125px;
  object-fit: contain;
  background: var(--surface-variant);
}
.comparison-grid strong,
.comparison-grid span {
  display: block;
  margin: 5px 12px 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 12px;
}
</style>
