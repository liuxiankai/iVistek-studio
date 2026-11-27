<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { NAlert, NButton, NProgress, NSelect, NTable, NTag } from 'naive-ui'
import { Plus, RefreshCw, Square } from '@lucide/vue'
import PagePagination from '../../components/PagePagination.vue'
import { request, message } from '../../lib/http'
import {
  categoryLabel,
  dateLabel,
  imageUrl,
  projectPath,
  type Page,
  type Project,
} from '../projects/api'
import ValidationCreateDialog from './ValidationCreateDialog.vue'
import ValidationImageDialog from './ValidationImageDialog.vue'
import ComparisonDialog from './ComparisonDialog.vue'
import ReviewAddDialog from './ReviewAddDialog.vue'
import ReviewsPanel from './ReviewsPanel.vue'
import { finished, percent, validationStates, type ResultCard, type ValidationRun } from './api'

const props = defineProps<{ project: Project }>()
const route = useRoute(),
  router = useRouter(),
  base = projectPath(props.project.id)
const runs = ref<ValidationRun[]>([]),
  selected = ref<ValidationRun | null>(null)
const page = ref(1),
  pageSize = ref(20),
  total = ref(0),
  loading = ref(false),
  error = ref('')
const cards = ref<ResultCard[]>([]),
  imagePage = ref(1),
  imagePageSize = ref(24),
  imageTotal = ref(0),
  imagesLoading = ref(false),
  imagesError = ref('')
const kind = ref('problems'),
  category = ref<string | null>(null)
const creating = ref(false),
  retry = ref<ValidationRun | null>(null),
  modelId = ref(''),
  cancelling = ref(false)
const openedImage = ref('')
const comparing = ref(false),
  addingReview = ref(false),
  reviewMessage = ref('')
const comparisonBase = ref<ValidationRun | null>(null)
const reviewsView = computed(() => route.query.view === 'reviews')
const imageIndex = computed(() =>
  cards.value.findIndex((item) => item.image_id === openedImage.value),
)
const controller = new AbortController()
let timer: ReturnType<typeof setTimeout> | undefined
let selectionSequence = 0,
  imagesSequence = 0
const filters = [
  { value: 'problems', label: '全部问题图片' },
  { value: 'false_positive', label: '有误检' },
  { value: 'false_negative', label: '有漏检' },
  { value: 'all', label: '全部图片' },
]

async function loadImages() {
  const run = selected.value
  if (!run) return
  const sequence = ++imagesSequence
  imagesLoading.value = true
  imagesError.value = ''
  const query = new URLSearchParams({
    page: String(imagePage.value),
    page_size: String(imagePageSize.value),
    kind: kind.value,
  })
  if (category.value) query.set('category', category.value)
  try {
    const result = await request<Page<ResultCard>>(
      `${base}/validations/${run.id}/images?${query}`,
      { signal: controller.signal },
    )
    if (sequence === imagesSequence) {
      cards.value = result.items
      imageTotal.value = result.total
    }
  } catch (cause) {
    if (sequence === imagesSequence && !controller.signal.aborted)
      imagesError.value = message(cause)
  } finally {
    if (sequence === imagesSequence) imagesLoading.value = false
  }
}
async function select(run: ValidationRun) {
  const sequence = ++selectionSequence
  ++imagesSequence
  selected.value = run
  imagePage.value = 1
  cards.value = []
  imageTotal.value = 0
  openedImage.value = ''
  reviewMessage.value = ''
  category.value = null
  error.value = ''
  try {
    const value = await request<ValidationRun>(`${base}/validations/${run.id}`, {
      signal: controller.signal,
    })
    if (sequence === selectionSequence) {
      selected.value = value
      await loadImages()
    }
  } catch (cause) {
    if (!controller.signal.aborted && sequence === selectionSequence) error.value = message(cause)
  }
}
async function load() {
  if (loading.value || controller.signal.aborted) return
  loading.value = true
  const sequence = selectionSequence
  try {
    const result = await request<Page<ValidationRun>>(
      `${base}/validations?page=${page.value}&page_size=${pageSize.value}`,
      {
        signal: controller.signal,
      },
    )
    runs.value = result.items
    total.value = result.total
    if (!selected.value && result.items[0]) await select(result.items[0])
    else if (selected.value) {
      const id = selected.value.id
      const value = await request<ValidationRun>(`${base}/validations/${id}`, {
        signal: controller.signal,
      })
      if (sequence === selectionSequence && selected.value?.id === id) {
        const changed = value.completed !== selected.value.completed
        selected.value = value
        if (changed) await loadImages()
      }
    }
    error.value = ''
  } catch (cause) {
    if (!controller.signal.aborted) error.value = message(cause)
  } finally {
    loading.value = false
  }
}
function schedule() {
  timer = setTimeout(async () => {
    if (!document.hidden && !reviewsView.value) await load()
    if (!controller.signal.aborted) schedule()
  }, 3000)
}
async function filterChanged() {
  openedImage.value = ''
  imagePage.value = 1
  await loadImages()
}
async function changePage(value: number) {
  page.value = value
  await load()
}
async function changeImagePage(value: number) {
  imagePage.value = value
  await loadImages()
}
async function navigate(offset: number) {
  const index = imageIndex.value + offset
  if (index >= 0 && index < cards.value.length) openedImage.value = cards.value[index]!.image_id
  else {
    await changeImagePage(imagePage.value + offset)
    if (imagesError.value) return
    const item = offset > 0 ? cards.value[0] : cards.value.at(-1)
    if (item) openedImage.value = item.image_id
  }
}
function create(run: ValidationRun | null = null) {
  comparisonBase.value = null
  retry.value = run
  modelId.value = ''
  creating.value = true
}
function prepareComparison() {
  comparisonBase.value = selected.value
  comparing.value = false
  retry.value = null
  modelId.value = ''
  creating.value = true
}
function reviewsAdded(result: { added: number; existing: number }) {
  addingReview.value = false
  reviewMessage.value = `已加入 ${result.added} 张，已有 ${result.existing} 张`
}
async function created(run: ValidationRun) {
  creating.value = false
  page.value = 1
  await router.replace({ query: {} })
  await select(run)
  await load()
}
async function cancel() {
  if (!selected.value || cancelling.value) return
  cancelling.value = true
  const id = selected.value.id
  try {
    const value = await request<ValidationRun>(`${base}/validations/${id}/cancel`, {
      method: 'POST',
      signal: controller.signal,
    })
    if (selected.value?.id === id) selected.value = value
    await load()
  } catch (cause) {
    if (!controller.signal.aborted) error.value = message(cause)
  } finally {
    cancelling.value = false
  }
}
onMounted(async () => {
  await load()
  if (typeof route.query.task === 'string') {
    try {
      const run = await request<ValidationRun>(
        `${base}/validations/${encodeURIComponent(route.query.task)}`,
        { signal: controller.signal },
      )
      if (!controller.signal.aborted) await select(run)
    } catch (cause) {
      if (!controller.signal.aborted) error.value = message(cause)
    }
  }
  schedule()
  if (typeof route.query.model === 'string' && !props.project.archived) {
    modelId.value = route.query.model
    creating.value = true
  }
})
onUnmounted(() => {
  controller.abort()
  clearTimeout(timer)
  ++selectionSequence
  ++imagesSequence
})
</script>

<template>
  <section class="validation-panel">
    <header class="panel-heading">
      <div>
        <h2>模型验证</h2>
        <p>对照人工标注，定位误检、漏检，检查模型在固定数据上的表现。</p>
      </div>
      <div class="project-header-actions">
        <NButton :loading="loading" @click="load"><RefreshCw :size="14" />刷新</NButton
        ><NButton type="primary" :disabled="project.archived" @click="create()"
          ><Plus :size="15" />创建验证</NButton
        >
      </div>
    </header>
    <nav class="validation-sections" aria-label="模型验证分区">
      <RouterLink :class="{ active: !reviewsView }" :to="{ query: {} }">验证记录</RouterLink
      ><RouterLink :class="{ active: reviewsView }" :to="{ query: { view: 'reviews' } }"
        >问题复核</RouterLink
      >
    </nav>
    <ReviewsPanel v-if="reviewsView" :project="project" />
    <template v-else>
      <NAlert v-if="error" type="error" :show-icon="false" role="alert" class="feedback">{{
        error
      }}</NAlert>
      <div v-if="!runs.length && !loading" class="empty-state">
        <h3>还没有模型验证记录</h3>
        <p>完成训练后，选择模型与数据集版本，即可逐张检查检测结果。</p>
        <RouterLink :to="`/projects/${project.id}/training`">查看模型训练</RouterLink>
      </div>
      <NTable v-if="runs.length" size="small" :single-line="false"
        ><thead>
          <tr>
            <th>验证名称</th>
            <th>模型 / 数据集</th>
            <th>状态</th>
            <th>进度</th>
            <th>创建日期</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="run in runs"
            :key="run.id"
            :class="{ 'validation-selected': selected?.id === run.id }"
          >
            <td>{{ run.name }}</td>
            <td>
              {{ run.context.model_name
              }}<small class="validation-secondary"
                >{{ run.context.dataset_name }} ·
                {{ run.options.split === 'val' ? '验证集' : '测试集' }}</small
              >
            </td>
            <td>
              <NTag
                size="small"
                :bordered="false"
                :type="
                  run.state === 'succeeded'
                    ? 'success'
                    : run.state === 'failed'
                      ? 'error'
                      : 'default'
                "
                >{{
                  run.cancel_requested && !finished.has(run.state)
                    ? '正在取消'
                    : validationStates[run.state]
                }}</NTag
              >
            </td>
            <td>{{ run.completed }} / {{ run.total }}</td>
            <td>{{ dateLabel(run.created_at) }}</td>
            <td><NButton text type="primary" @click="select(run)">查看结果</NButton></td>
          </tr>
        </tbody></NTable
      >
      <PagePagination
        v-if="total"
        :page="page"
        :total="total"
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
      <section v-if="selected" class="validation-detail">
        <header class="panel-heading">
          <div>
            <h3>{{ selected.name }}</h3>
            <p>
              {{ selected.context.model_name }} · {{ selected.context.dataset_name }} · 置信度
              {{ selected.options.confidence }} · 匹配 IoU {{ selected.options.match_iou }} · 输入
              {{ selected.options.image_size }}
            </p>
          </div>
          <NButton
            v-if="!finished.has(selected.state)"
            :loading="cancelling"
            :disabled="selected.cancel_requested"
            @click="cancel"
            ><Square :size="14" />{{ selected.cancel_requested ? '正在取消' : '取消验证' }}</NButton
          ><NButton v-else :disabled="project.archived" @click="create(selected)"
            >重新创建验证</NButton
          >
          <NButton v-if="selected.state === 'succeeded'" @click="comparing = true"
            >对比模型</NButton
          >
        </header>
        <NAlert v-if="selected.error" type="warning" :show-icon="false" class="feedback">{{
          selected.error
        }}</NAlert>
        <NAlert
          v-for="warning in selected.context.warnings"
          :key="warning"
          type="warning"
          :show-icon="false"
          class="feedback"
          >{{ warning }}</NAlert
        >
        <NProgress
          v-if="!finished.has(selected.state)"
          type="line"
          :percentage="Math.round((selected.completed / selected.total) * 100)"
        />
        <p class="muted">
          {{ validationStates[selected.state] }} · 已验证 {{ selected.completed }} /
          {{ selected.total }} 张。{{
            selected.state === 'succeeded'
              ? '以下为全部结果。'
              : '以下仅为已完成图片的阶段结果，不能作为最终结论。'
          }}
        </p>
        <div class="validation-metrics">
          <div>
            <span>精确率</span><strong>{{ percent(selected.report.precision) }}</strong>
          </div>
          <div>
            <span>召回率</span><strong>{{ percent(selected.report.recall) }}</strong>
          </div>
          <div>
            <span>F1</span><strong>{{ percent(selected.report.f1) }}</strong>
          </div>
          <div>
            <span>正确目标</span><strong>{{ selected.report.tp }}</strong>
          </div>
          <div class="metric-fp">
            <span>误检目标</span><strong>{{ selected.report.fp }}</strong>
          </div>
          <div class="metric-fn">
            <span>漏检目标</span><strong>{{ selected.report.fn }}</strong>
          </div>
        </div>
        <p class="muted">
          指标按本次阈值计算，不等同于训练页的
          mAP。误检：预测未匹配标注；漏检：标注未匹配预测。类别识别错误会同时计入误检和漏检；无可计算样本时显示“—”。
        </p>
        <details class="validation-class-table" open>
          <summary>各类别表现</summary>
          <NTable size="small" :single-line="false"
            ><thead>
              <tr>
                <th>类别</th>
                <th>正确</th>
                <th>误检</th>
                <th>漏检</th>
                <th>精确率</th>
                <th>召回率</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="item in selected.report.categories" :key="item.id">
                <td>{{ categoryLabel(item) }}</td>
                <td>{{ item.tp }}</td>
                <td>{{ item.fp }}</td>
                <td>{{ item.fn }}</td>
                <td>{{ percent(item.precision) }}</td>
                <td>{{ percent(item.recall) }}</td>
              </tr>
            </tbody></NTable
          >
        </details>
        <div v-if="selected.state === 'succeeded'" class="review-toolbar">
          <NButton :disabled="project.archived" @click="addingReview = true"
            >将筛选问题加入复核</NButton
          ><span v-if="reviewMessage">{{ reviewMessage }}</span
          ><RouterLink :to="{ query: { view: 'reviews', run: selected.id } }"
            >查看本次复核列表</RouterLink
          >
        </div>
        <header class="panel-heading validation-results-heading">
          <div>
            <h3>逐图检查</h3>
            <p>点击图片查看原图、人工标注与模型预测。</p>
          </div>
          <div class="validation-filters">
            <NSelect
              v-model:value="kind"
              aria-label="结果筛选"
              :options="filters"
              @update:value="filterChanged"
            /><NSelect
              v-model:value="category"
              aria-label="类别筛选"
              clearable
              filterable
              placeholder="全部类别"
              :options="
                selected.context.categories.map((item) => ({
                  value: item.id,
                  label: categoryLabel(item),
                }))
              "
              @update:value="filterChanged"
            />
          </div>
        </header>
        <NAlert v-if="imagesError" type="error" :show-icon="false" role="alert"
          >{{ imagesError }} <NButton size="tiny" @click="loadImages">重试加载图片</NButton></NAlert
        >
        <p v-if="imagesLoading" class="muted">正在加载图片…</p>
        <div v-else-if="!cards.length && !imagesError" class="empty-state">
          <h3>{{ selected.completed ? '当前条件下没有图片' : '正在等待首张验证结果' }}</h3>
          <p>
            {{
              kind !== 'all'
                ? '可以切换到全部图片，检查正确检测与无目标样本。'
                : '图片验证完成后会显示在这里。'
            }}
          </p>
        </div>
        <div class="validation-grid" :aria-busy="imagesLoading">
          <button
            v-for="card in cards"
            :key="card.image_id"
            type="button"
            :disabled="imagesLoading"
            class="validation-card"
            :aria-label="`查看 ${card.filename}`"
            @click="openedImage = card.image_id"
          >
            <img
              :src="imageUrl(project.id, card.image_id, 'thumbnail')"
              alt=""
              loading="lazy"
            /><strong :title="card.filename">{{ card.filename }}</strong>
            <div>
              <span>正确 {{ card.tp }}</span
              ><span :class="{ 'count-fp': card.fp }">误检 {{ card.fp }}</span
              ><span :class="{ 'count-fn': card.fn }">漏检 {{ card.fn }}</span>
            </div>
            <small v-if="card.limit_reached">预测数量达到上限</small>
          </button>
        </div>
        <PagePagination
          :page="imagePage"
          :total="imageTotal"
          :page-size="imagePageSize"
          :busy="imagesLoading"
          @change="changeImagePage"
          @size-change="
            ($event) => {
              imagePageSize = $event
              changeImagePage(1)
            }
          "
        />
      </section>
    </template>
    <ValidationCreateDialog
      v-if="creating"
      :project-id="project.id"
      :retry="retry"
      :model-id="modelId"
      :comparison-base="comparisonBase"
      @close="creating = false"
      @created="created"
    />
    <ValidationImageDialog
      v-if="openedImage && selected"
      :project-id="project.id"
      :run="selected"
      :editable="!project.archived"
      :image-id="openedImage"
      :previous="imageIndex > 0 || imagePage > 1"
      :next="(imagePage - 1) * imagePageSize + imageIndex + 1 < imageTotal"
      @close="openedImage = ''"
      @navigate="navigate"
    />
    <ComparisonDialog
      v-if="comparing && selected"
      :project-id="project.id"
      :run="selected"
      :editable="!project.archived"
      @close="comparing = false"
      @prepare="prepareComparison"
    />
    <ReviewAddDialog
      v-if="addingReview && selected"
      :project-id="project.id"
      :run-id="selected.id"
      :kind="kind"
      :category="category"
      @close="addingReview = false"
      @added="reviewsAdded"
    />
  </section>
</template>

<style scoped>
.validation-sections {
  display: flex;
  gap: 22px;
  margin: 8px 0 22px;
  border-bottom: 1px solid var(--border);
}
.validation-sections a {
  padding: 10px 2px;
  color: var(--muted);
  text-decoration: none;
  border-bottom: 2px solid transparent;
}
.validation-sections a.active {
  color: var(--accent);
  border-bottom-color: var(--accent);
}
.review-toolbar {
  display: flex;
  align-items: center;
  gap: 16px;
  margin: 20px 0;
}
.validation-secondary {
  display: block;
  color: var(--muted);
  margin-top: 3px;
}
.validation-selected td {
  background: var(--accent-soft);
}
.validation-detail {
  border-top: 1px solid var(--border);
  margin-top: 24px;
  padding-top: 24px;
}
.validation-metrics {
  display: grid;
  grid-template-columns: repeat(6, 1fr);
  gap: 12px;
  margin-top: 18px;
}
.validation-metrics > div {
  background: var(--surface-soft);
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 14px 16px;
}
.validation-metrics span {
  display: block;
  color: var(--muted);
  font-size: 12px;
}
.validation-metrics strong {
  display: block;
  font-size: 25px;
  margin-top: 5px;
  font-variant-numeric: tabular-nums;
}
.metric-fp strong,
.count-fp {
  color: var(--danger);
}
.metric-fn strong,
.count-fn {
  color: var(--warning);
}
.validation-class-table {
  margin: 22px 0;
}
.validation-class-table summary {
  cursor: pointer;
  font-weight: 600;
  margin-bottom: 12px;
}
.validation-results-heading {
  margin-top: 26px;
}
.validation-filters {
  display: flex;
  gap: 12px;
  width: 410px;
}
.validation-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(195px, 1fr));
  gap: 16px;
}
.validation-card {
  padding: 0 0 12px;
  border: 1px solid var(--border);
  border-radius: 9px;
  background: var(--surface);
  overflow: hidden;
  text-align: left;
  cursor: pointer;
  color: inherit;
}
.validation-card:hover {
  border-color: var(--accent);
  box-shadow: var(--shadow-raised);
}
.validation-card img {
  width: 100%;
  height: 150px;
  display: block;
  object-fit: contain;
  background: var(--surface-variant);
}
.validation-card strong {
  display: block;
  margin: 12px 12px 7px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 13px;
}
.validation-card > div {
  display: flex;
  justify-content: space-between;
  margin: 0 12px;
  font-size: 12px;
}
.validation-card small {
  display: block;
  margin: 8px 12px 0;
  color: var(--warning);
}
</style>
