<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { NAlert, NButton, NSelect, NTable } from 'naive-ui'
import AppDialog from '../../components/AppDialog.vue'
import PagePagination from '../../components/PagePagination.vue'
import { request, message } from '../../lib/http'
import { categoryLabel, imageUrl, projectPath, type Page } from '../projects/api'
import ComparisonImageDialog from './ComparisonImageDialog.vue'
import { percent, type Comparison, type ValidationRun, type Metrics } from './api'
const props = defineProps<{ projectId: string; run: ValidationRun; editable: boolean }>()
const emit = defineEmits<{ close: []; prepare: [] }>()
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
const controller = new AbortController()
let sequence = 0
const index = computed(
  () => result.value?.images.items.findIndex((item) => item.image_id === openedImage.value) ?? -1,
)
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
  if (!baseline.value) return
  const current = ++sequence
  loading.value = true
  error.value = ''
  result.value = null
  try {
    const query = new URLSearchParams({
      baseline: baseline.value,
      page: String(page.value),
      page_size: String(pageSize.value),
      kind: kind.value,
    })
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
      <header class="panel-heading">
        <div>
          <h3>当前模型 · {{ run.context.model_name }}</h3>
          <p>
            {{ run.context.dataset_name }} ·
            {{ run.options.split === 'val' ? '验证集' : '测试集' }} · 置信度
            {{ run.options.confidence }} · 匹配 IoU {{ run.options.match_iou }} · 输入
            {{ run.options.image_size }}
          </p>
        </div>
        <NButton :disabled="!editable" @click="emit('prepare')">同条件验证其他模型</NButton>
      </header>
      <label class="field"
        ><span>选择基准验证记录</span
        ><NSelect
          v-model:value="baseline"
          aria-label="基准验证记录"
          :options="
            candidates.map((item) => ({
              value: item.id,
              label: `${item.name} · ${item.context.model_name}${item.reason ? `（${item.reason}）` : ''}`,
              disabled: !!item.reason,
            }))
          "
          :loading="candidatesLoading"
          placeholder="选择可比较的验证记录"
          @update:value="filterChanged"
      /></label>
      <NButton
        v-if="candidatePage * 20 < candidateTotal"
        size="small"
        :loading="candidatesLoading"
        @click="more"
        >加载更多验证记录</NButton
      >
      <p v-if="!candidatesLoading && !candidates.some((item) => !item.reason)" class="muted">
        当前列表暂无满足条件的基准。可加载更多记录，或按当前条件验证另一个模型。
      </p>
      <NAlert v-if="error" type="error" :show-icon="false" role="alert"
        >{{ error }}
        <NButton size="tiny" @click="baseline ? compare() : more()">重试加载</NButton></NAlert
      >
      <p v-if="loading" class="muted">正在比较验证结果…</p>
      <template v-if="result">
        <NAlert
          v-for="warning in result.warnings"
          :key="warning"
          type="warning"
          :show-icon="false"
          class="feedback"
          >{{ warning }}</NAlert
        >
        <NTable class="comparison-metrics" size="small" :single-line="false"
          ><thead>
            <tr>
              <th>指标</th>
              <th>基准 · {{ result.baseline.context.model_name }}</th>
              <th>当前 · {{ result.candidate.context.model_name }}</th>
              <th>当前相对基准变化</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="metric in metrics" :key="metric.key">
              <td>{{ metric.name }}</td>
              <td>
                {{
                  metric.ratio
                    ? percent(result.baseline.report[metric.key])
                    : result.baseline.report[metric.key]
                }}
              </td>
              <td>
                {{
                  metric.ratio
                    ? percent(result.candidate.report[metric.key])
                    : result.candidate.report[metric.key]
                }}
              </td>
              <td>
                {{
                  delta(
                    result.candidate.report[metric.key],
                    result.baseline.report[metric.key],
                    metric.ratio,
                  )
                }}
              </td>
            </tr>
          </tbody></NTable
        >
        <details class="comparison-classes">
          <summary>各类别变化</summary>
          <NTable size="small" :single-line="false"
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
              <tr v-for="item in result.candidate.report.categories" :key="item.id">
                <td>{{ categoryLabel(item) }}</td>
                <td>
                  {{
                    delta(
                      item.precision,
                      result.baseline.report.categories.find((c) => c.id === item.id)?.precision ??
                        null,
                      true,
                    )
                  }}
                </td>
                <td>
                  {{
                    delta(
                      item.recall,
                      result.baseline.report.categories.find((c) => c.id === item.id)?.recall ??
                        null,
                      true,
                    )
                  }}
                </td>
                <td>
                  {{
                    delta(
                      item.fp,
                      result.baseline.report.categories.find((c) => c.id === item.id)?.fp ?? null,
                    )
                  }}
                </td>
                <td>
                  {{
                    delta(
                      item.fn,
                      result.baseline.report.categories.find((c) => c.id === item.id)?.fn ?? null,
                    )
                  }}
                </td>
              </tr>
            </tbody></NTable
          >
        </details>
        <header class="panel-heading">
          <div>
            <h3>同图检查</h3>
            <p>
              问题目标减少 {{ result.changes.fewer }} 张 · 增加 {{ result.changes.more }} 张 · 持平
              {{ result.changes.equal }}
              张。按误检与漏检数量之和分组，持平图片的具体检测结果仍可能不同。
            </p>
          </div>
          <NSelect
            v-model:value="kind"
            class="comparison-filter"
            aria-label="对比图片筛选"
            :options="[
              { value: 'all', label: '全部图片' },
              { value: 'more', label: '问题目标增加' },
              { value: 'fewer', label: '问题目标减少' },
              { value: 'equal', label: '问题目标持平' },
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
        <p v-if="!result.images.total" class="muted">当前条件下没有图片。</p>
        <PagePagination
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
      </template></div
  ></AppDialog>
  <ComparisonImageDialog
    v-if="openedImage && result"
    :project-id="projectId"
    :comparison="result"
    :image-id="openedImage"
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
.comparison-metrics {
  margin-top: 18px;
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
