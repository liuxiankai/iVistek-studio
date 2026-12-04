<script setup lang="ts">
import { runsModels } from '../accounts/session'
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
import ThresholdAnalysis from './ThresholdAnalysis.vue'
import ValidationRuntime from './ValidationRuntime.vue'
import ValidationClassTable from './ValidationClassTable.vue'
import ComparisonDialog from './ComparisonDialog.vue'
import ReviewAddDialog from './ReviewAddDialog.vue'
import { useReviewReturn, restoreReviewRow } from './reviewReturn'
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
const thresholdOpen = ref(false)
const missingReport = ref('')
const comparing = ref(false),
  addingReview = ref(false),
  reviewMessage = ref('')
const projectBaseline = ref<ValidationRun | null>(null)
const baselineError = ref(''),
  baselineBusy = ref(false)
const comparisonBase = ref<ValidationRun | null>(null)
const reviewsView = computed(() => route.query.view === 'reviews')
const imageIndex = computed(() =>
  cards.value.findIndex((item) => item.image_id === openedImage.value),
)
const saved = useReviewReturn((image) =>
  reviewsView.value
    ? undefined
    : {
        view: 'results',
        page: page.value,
        pageSize: pageSize.value,
        kind: kind.value,
        category: category.value,
        imagePage: imagePage.value,
        imagePageSize: imagePageSize.value,
        index: cards.value.findIndex((item) => item.image_id === image),
      },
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
const selectedClass = computed(() =>
  selected.value?.report.categories.find((item) => item.id === category.value),
)
const scopeName = computed(() =>
  selectedClass.value ? categoryLabel(selectedClass.value) : '全部类别',
)
const issueLabel = computed(() =>
  kind.value === 'false_positive' ? '误检' : kind.value === 'false_negative' ? '漏检' : '',
)
const scopeCounts = computed(() => selectedClass.value ?? selected.value?.report)
const scopeTargetCount = computed(() =>
  kind.value === 'false_positive' ? scopeCounts.value?.fp : scopeCounts.value?.fn,
)
const visibleCards = computed(() =>
  cards.value.map((card) => ({ ...card, counts: category.value ? card.category_counts : card })),
)
const emptyImageTitle = computed(() => {
  const run = selected.value
  if (!run?.completed)
    return run && finished.has(run.state) ? '没有已完成的图片' : '正在等待首张验证结果'
  if (run.state === 'succeeded' && !run.report.fp && !run.report.fn && kind.value !== 'all')
    return '本次验证未发现误检或漏检'
  return '当前条件下没有图片'
})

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
async function select(run: ValidationRun, restore = false) {
  const sequence = ++selectionSequence
  ++imagesSequence
  selected.value = run
  imagePage.value = restore && saved?.view === 'results' ? saved.imagePage : 1
  cards.value = []
  imageTotal.value = 0
  openedImage.value = ''
  reviewMessage.value = ''
  category.value = restore && saved?.view === 'results' ? saved.category : null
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
  reviewMessage.value = ''
  imagePage.value = 1
  cards.value = []
  imageTotal.value = 0
  await loadImages()
}
function setImageFilter(value: string | null, issue: string) {
  category.value = value
  kind.value = issue
  void filterChanged()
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
function create(run: ValidationRun | null = null, model = '') {
  comparisonBase.value = null
  retry.value = run
  modelId.value = model
  creating.value = true
}
function prepareComparison(reference?: ValidationRun) {
  comparisonBase.value = reference ?? selected.value
  comparing.value = false
  retry.value = null
  modelId.value = reference ? (selected.value?.model_id ?? '') : ''
  creating.value = true
}
async function loadBaseline() {
  try {
    const result = await request<{ run: ValidationRun | null }>(`${base}/validation-baseline`, {
      signal: controller.signal,
    })
    projectBaseline.value = result.run
    baselineError.value = ''
  } catch (cause) {
    if (!controller.signal.aborted) baselineError.value = message(cause)
  }
}
async function setBaseline() {
  if (!selected.value || baselineBusy.value) return
  baselineBusy.value = true
  try {
    const result = await request<{ run: ValidationRun }>(`${base}/validation-baseline`, {
      method: 'PUT',
      body: JSON.stringify({
        run_id: selected.value.id,
        expected_run_id: projectBaseline.value?.id ?? null,
      }),
      signal: controller.signal,
    })
    projectBaseline.value = result.run
    baselineError.value = ''
  } catch (cause) {
    if (!controller.signal.aborted) baselineError.value = message(cause)
  } finally {
    baselineBusy.value = false
  }
}
function useBaseline(source: ValidationRun | null = projectBaseline.value) {
  comparisonBase.value = source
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
  missingReport.value = ''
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
  if (!reviewsView.value && saved?.view === 'results') {
    page.value = saved.page
    pageSize.value = saved.pageSize
    kind.value = saved.kind
    imagePageSize.value = saved.imagePageSize
    try {
      const run = await request<ValidationRun>(
        base + '/validations/' + encodeURIComponent(saved.run),
        { signal: controller.signal },
      )
      await select(run, true)
      await load()
      await loadBaseline()
      if (!controller.signal.aborted) await restoreReviewRow(saved)
    } catch (cause) {
      if (!controller.signal.aborted) error.value = message(cause)
    }
    if (!controller.signal.aborted) schedule()
    return
  }
  await load()
  await loadBaseline()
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
  if (typeof route.query.compareModel === 'string') {
    const id = route.query.compareModel
    try {
      const result = await request<Page<ValidationRun>>(
        base + '/validations?completed_model=' + encodeURIComponent(id) + '&page_size=1',
        { signal: controller.signal },
      )
      const run = result.items[0]
      if (run && run.model_id === id) {
        await select(run)
        comparing.value = true
      } else missingReport.value = id
    } catch (cause) {
      if (!controller.signal.aborted) error.value = message(cause)
    }
  }
  schedule()
  if (
    typeof route.query.model === 'string' &&
    !(props.project.archived || !runsModels(props.project))
  ) {
    modelId.value = route.query.model
    if (projectBaseline.value?.model_id !== modelId.value)
      comparisonBase.value = projectBaseline.value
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
    <NAlert v-if="missingReport" :show-icon="false"
      >此模型还没有完整的验证报告。<NButton
        v-if="!(project.archived || !runsModels(project))"
        text
        @click="create(null, missingReport)"
        >验证此模型</NButton
      ></NAlert
    >
    <header class="panel-heading">
      <div>
        <h2>模型验证</h2>
        <p>对照人工标注，定位误检、漏检，检查模型在固定数据上的表现。</p>
      </div>
      <div class="project-header-actions">
        <NButton :loading="loading" @click="load"><RefreshCw :size="14" />刷新</NButton
        ><NButton
          type="primary"
          :disabled="project.archived || !runsModels(project)"
          @click="create()"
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
    <ReviewsPanel v-if="reviewsView" :project="project" @compare="useBaseline" />
    <template v-else>
      <section class="baseline-card" aria-label="项目评估基准">
        <div>
          <h3>项目评估基准</h3>
          <p v-if="projectBaseline">
            <strong>{{ projectBaseline.name }}</strong> ·
            {{ projectBaseline.context.dataset_name }} ·
            {{
              projectBaseline.options.split === 'val' ? '验证集 · 日常选模' : '测试集 · 独立验收'
            }}
            · 置信度 {{ projectBaseline.options.confidence }} · IoU
            {{ projectBaseline.options.match_iou }} · {{ projectBaseline.options.image_size }} 像素
          </p>
          <p v-else>从一份完整验证结果设定基准，后续模型沿用同一份数据和评估参数。</p>
          <small
            >固定基准用于对照，不代表模型已通过验收。验证集用于调参，测试集用于最终独立验收。</small
          >
        </div>
        <div v-if="projectBaseline" class="project-header-actions">
          <NButton @click="select(projectBaseline)">查看基准</NButton
          ><NButton
            type="primary"
            :disabled="project.archived || !runsModels(project)"
            @click="useBaseline()"
            >按基准验证模型</NButton
          >
        </div>
      </section>
      <NAlert v-if="baselineError" type="warning" :show-icon="false"
        >{{ baselineError }} <NButton size="tiny" @click="loadBaseline">刷新基准</NButton></NAlert
      >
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
            :disabled="selected.cancel_requested || !runsModels(project)"
            @click="cancel"
            ><Square :size="14" />{{ selected.cancel_requested ? '正在取消' : '取消验证' }}</NButton
          ><NButton
            v-else
            :disabled="project.archived || !runsModels(project)"
            @click="create(selected)"
            >重新创建验证</NButton
          >
          <NButton
            v-if="selected.state === 'succeeded'"
            :disabled="
              project.archived || !runsModels(project) || projectBaseline?.id === selected.id
            "
            :loading="baselineBusy"
            @click="setBaseline"
            >{{ projectBaseline?.id === selected.id ? '当前项目基准' : '设为项目基准' }}</NButton
          >
          <NButton v-if="selected.state === 'succeeded'" @click="thresholdOpen = true"
            >阈值分析</NButton
          >
          <NButton v-if="selected.state === 'succeeded'" @click="comparing = true"
            >对比模型</NButton
          >
        </header>
        <ValidationRuntime :run="selected" />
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
        <div class="issue-explorer">
          <ValidationClassTable
            :run="selected"
            :category="category"
            :kind="kind"
            @inspect="setImageFilter"
          />
          <section class="results-pane" aria-label="逐图检查">
            <header class="results-header">
              <div>
                <h3>
                  {{ issueLabel ? issueLabel + '图片' : kind === 'all' ? '全部图片' : '问题图片' }}
                </h3>
                <p role="status">
                  {{ scopeName
                  }}<template v-if="!imagesLoading && !imagesError">
                    ·
                    <template v-if="issueLabel"
                      >{{ issueLabel }} {{ scopeTargetCount }} 个目标，涉及
                    </template>
                    <template v-else-if="kind === 'problems'"
                      >误检 {{ scopeCounts?.fp }} 个、漏检 {{ scopeCounts?.fn }} 个，涉及 </template
                    >{{ imageTotal }} 张图片</template
                  >
                </p>
              </div>
              <div v-if="selected.state === 'succeeded'" class="review-toolbar">
                <NButton
                  size="small"
                  :disabled="
                    project.archived ||
                    !runsModels(project) ||
                    imagesLoading ||
                    !!imagesError ||
                    !imageTotal ||
                    (scopeCounts?.fp ?? 0) + (scopeCounts?.fn ?? 0) === 0
                  "
                  @click="addingReview = true"
                  >将筛选问题加入复核</NButton
                >
                <RouterLink :to="{ query: { view: 'reviews', run: selected.id } }"
                  >查看本次复核列表</RouterLink
                >
              </div>
            </header>
            <p v-if="reviewMessage" role="status" class="muted">{{ reviewMessage }}</p>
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
            <NAlert v-if="imagesError" type="error" :show-icon="false" role="alert"
              >{{ imagesError }}
              <NButton size="tiny" @click="loadImages">重试加载图片</NButton></NAlert
            >
            <p v-if="imagesLoading" class="muted">正在加载图片…</p>
            <div v-else-if="!cards.length && !imagesError" class="empty-state">
              <h3>{{ emptyImageTitle }}</h3>
              <NButton
                v-if="selected.completed && (kind !== 'all' || category)"
                size="small"
                @click="setImageFilter(null, 'all')"
                >查看全部图片</NButton
              >
            </div>
            <div v-if="!imagesError && !imagesLoading" class="validation-grid">
              <button
                v-for="card in visibleCards"
                :key="card.image_id"
                type="button"
                :disabled="imagesLoading"
                class="validation-card"
                :data-review-row="selected.id + '/' + card.image_id"
                :aria-label="`查看 ${card.filename}`"
                @click="openedImage = card.image_id"
              >
                <img
                  :src="imageUrl(project.id, card.image_id, 'thumbnail')"
                  alt=""
                  loading="lazy"
                /><strong :title="card.filename">{{ card.filename }}</strong>
                <div v-if="card.counts">
                  <span>正确 {{ card.counts.tp }}</span
                  ><span :class="{ 'count-fp': card.counts.fp }">误检 {{ card.counts.fp }}</span
                  ><span :class="{ 'count-fn': card.counts.fn }">漏检 {{ card.counts.fn }}</span>
                </div>
                <small v-if="card.limit_reached">预测数量达到上限</small>
              </button>
            </div>
            <PagePagination
              v-if="imageTotal > imagePageSize || imagePage > 1"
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
        </div>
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
      :editable="!(project.archived || !runsModels(project))"
      :image-id="openedImage"
      :kind="kind"
      :category-id="category"
      :previous="imageIndex > 0 || imagePage > 1"
      :next="(imagePage - 1) * imagePageSize + imageIndex + 1 < imageTotal"
      @close="openedImage = ''"
      @navigate="navigate"
    />
    <ThresholdAnalysis
      v-if="thresholdOpen && selected"
      :project-id="project.id"
      :run="selected"
      :editable="!(project.archived || !runsModels(project))"
      @close="thresholdOpen = false"
    />
    <ComparisonDialog
      v-if="comparing && selected"
      :project-id="project.id"
      :run="selected"
      :editable="!(project.archived || !runsModels(project))"
      @close="comparing = false"
      @prepare="prepareComparison"
    />
    <ReviewAddDialog
      v-if="addingReview && selected"
      :project-id="project.id"
      :run-id="selected.id"
      :kind="kind"
      :category="category"
      :category-label="category ? scopeName : undefined"
      @close="addingReview = false"
      @added="reviewsAdded"
    />
  </section>
</template>

<style scoped>
.baseline-card {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 20px;
  margin: 16px 0;
  padding: 18px 20px;
  border: 1px solid var(--border);
  border-left: 3px solid var(--accent);
  border-radius: 8px;
  background: var(--surface);
}
.baseline-card h3 {
  margin: 0;
  font-size: 14px;
}
.baseline-card p {
  margin: 8px 0;
  font-size: 12px;
}
.baseline-card small {
  color: var(--muted);
}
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
.issue-explorer {
  display: grid;
  grid-template-columns: minmax(270px, 0.85fr) minmax(0, 1.65fr);
  align-items: start;
  gap: 16px;
  margin-top: 18px;
}
.results-pane {
  min-width: 0;
  border: 1px solid var(--border);
  border-radius: 9px;
  padding: 14px;
  background: var(--surface);
}
.results-header {
  display: flex;
  justify-content: space-between;
  align-items: start;
  gap: 12px;
}
.results-header h3 {
  margin: 0;
}
.results-header p {
  margin: 4px 0 0;
  font-size: 13px;
  color: var(--muted);
}
.validation-filters {
  display: grid;
  grid-template-columns: minmax(110px, 0.7fr) minmax(150px, 1fr);
  gap: 8px;
  margin: 12px 0;
}
.results-pane .review-toolbar {
  margin: 0;
  align-items: flex-end;
  gap: 4px;
  flex-direction: column;
}
.review-toolbar a {
  color: var(--accent);
  font-size: 13px;
}
.validation-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(min(155px, 100%), 1fr));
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
  height: 120px;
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
