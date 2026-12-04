<script setup lang="ts">
import { runsModels } from '../accounts/session'
import { computed, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { NAlert, NButton, NSelect, NTable, NTag } from 'naive-ui'
import { RefreshCw } from '@lucide/vue'
import PagePagination from '../../components/PagePagination.vue'
import { request, message } from '../../lib/http'
import { imageUrl, projectPath, type Project } from '../projects/api'
import { useReviewReturn, restoreReviewRow } from './reviewReturn'
import { reviewLabels, type ReviewPage, type ValidationRun } from './api'
const props = defineProps<{ project: Project }>()
const emit = defineEmits<{ compare: [source: ValidationRun] }>()
const route = useRoute(),
  router = useRouter()
const status = ref('pending'),
  page = ref(1),
  pageSize = ref(48),
  result = ref<ReviewPage | null>(null),
  loading = ref(false),
  error = ref('')
const runId = computed(() => (typeof route.query.run === 'string' ? route.query.run : ''))
const newIssuesBaseline = computed(() =>
  typeof route.query.new_issues_baseline === 'string' ? route.query.new_issues_baseline : undefined,
)
const saved = useReviewReturn((image, run) => ({
  view: 'reviews',
  status: status.value,
  page: page.value,
  pageSize: pageSize.value,
  index:
    result.value?.items.findIndex((item) => item.id === image && item.review.run_id === run) ?? -1,
}))
let returning = saved?.view === 'reviews' ? saved : undefined
let controller: AbortController | undefined
let sourceRequest: AbortController | undefined
const preparing = ref(false)
async function validateOtherModel() {
  sourceRequest?.abort()
  const current = new AbortController()
  sourceRequest = current
  preparing.value = true
  error.value = ''
  try {
    const source = await request<ValidationRun>(
      `${projectPath(props.project.id)}/validations/${encodeURIComponent(runId.value)}`,
      { signal: current.signal },
    )
    if (!current.signal.aborted) emit('compare', source)
  } catch (cause) {
    if (!current.signal.aborted) error.value = message(cause)
  } finally {
    if (!current.signal.aborted) preparing.value = false
  }
}
async function load() {
  controller?.abort()
  const current = new AbortController()
  controller = current
  loading.value = true
  error.value = ''
  const query = new URLSearchParams({
    status: status.value,
    page: String(page.value),
    page_size: String(pageSize.value),
  })
  if (runId.value) query.set('run_id', runId.value)
  if (newIssuesBaseline.value) query.set('new_issues_baseline', newIssuesBaseline.value)
  try {
    const value = await request<ReviewPage>(`${projectPath(props.project.id)}/reviews?${query}`, {
      signal: current.signal,
    })
    if (current.signal.aborted) return
    const lastPage = Math.max(1, Math.ceil(value.total / pageSize.value))
    if (page.value > lastPage) {
      page.value = lastPage
      await load()
      return
    }
    result.value = value
    if (returning) {
      const position = returning
      returning = undefined
      await restoreReviewRow(position)
    }
  } catch (cause) {
    if (!current.signal.aborted) error.value = message(cause)
  } finally {
    if (!current.signal.aborted) loading.value = false
  }
}
watch(
  [runId, newIssuesBaseline, () => route.query.status],
  () => {
    result.value = null
    sourceRequest?.abort()
    preparing.value = false
    page.value = returning?.page ?? 1
    const queryStatus = route.query.status
    status.value =
      typeof queryStatus === 'string' &&
      ['pending', 'all', 'corrected', 'confirmed', 'resolved'].includes(queryStatus)
        ? queryStatus
        : 'pending'
    if (returning) {
      status.value = returning.status
      pageSize.value = returning.pageSize
    }
    void load()
  },
  { immediate: true },
)
onUnmounted(() => {
  controller?.abort()
  sourceRequest?.abort()
})
function filterChanged(value: string) {
  void router.replace({ query: { ...route.query, status: value } })
}
function changePage(value: number) {
  page.value = value
  void load()
}
</script>
<template>
  <section class="reviews-panel">
    <header class="panel-heading">
      <div>
        <h3>{{ newIssuesBaseline ? '新增问题复核' : '问题复核' }}</h3>
        <p>
          <template v-if="result?.new_issues_baseline_name"
            >对比基准 {{ result.new_issues_baseline_name }} ·
          </template>
          待复核 {{ result?.counts.pending ?? 0 }} 张 · 标注已修正
          {{ result?.counts.corrected ?? 0 }} 张 · 标注无误 {{ result?.counts.confirmed ?? 0 }} 张
        </p>
      </div>
      <div class="project-header-actions">
        <NButton :loading="loading" @click="load"><RefreshCw :size="14" />刷新复核列表</NButton
        ><NButton
          v-if="runId && !(project.archived || !runsModels(project))"
          :loading="preparing"
          @click="validateOtherModel"
          >同条件验证其他模型</NButton
        ><NButton
          v-if="runId && !(project.archived || !runsModels(project))"
          type="primary"
          @click="
            router.push({ path: `/projects/${project.id}/datasets`, query: { review: runId } })
          "
          >创建迭代版本</NButton
        >
      </div>
    </header>
    <NAlert type="info" :show-icon="false" class="feedback"
      >标注无误的图片保留为模型误检或漏检案例。复核后再次保存标注，该图会回到待复核。</NAlert
    >
    <div class="review-filters">
      <NSelect
        :value="status"
        aria-label="复核状态筛选"
        :options="[
          { value: 'pending', label: '待复核' },
          { value: 'corrected', label: '标注已修正' },
          { value: 'confirmed', label: '标注无误' },
          { value: 'resolved', label: '全部已复核' },
          { value: 'all', label: '全部复核记录' },
        ]"
        @update:value="filterChanged"
      /><NButton
        v-if="newIssuesBaseline"
        @click="router.replace({ query: { view: 'reviews', run: runId, status } })"
        >查看本次全部复核</NButton
      ><NButton v-else-if="runId" @click="router.replace({ query: { view: 'reviews', status } })"
        >查看全部来源</NButton
      >
    </div>
    <NAlert v-if="error" type="error" :show-icon="false" role="alert">{{ error }}</NAlert>
    <p v-if="!loading && !result?.items.length" class="empty-state">
      当前没有匹配的复核图片。可从验证结果中将问题图片加入复核。
    </p>
    <NTable v-else size="small" :single-line="false"
      ><thead>
        <tr>
          <th>图片</th>
          <th>来源验证</th>
          <th>原验证问题</th>
          <th>复核状态</th>
          <th>操作</th>
        </tr>
      </thead>
      <tbody>
        <tr
          v-for="item in result?.items ?? []"
          :key="`${item.review.run_id}-${item.id}`"
          :data-review-row="item.review.run_id + '/' + item.id"
        >
          <td>
            <div class="review-image">
              <img
                :src="imageUrl(project.id, item.id, 'thumbnail')"
                alt=""
                loading="lazy"
              /><span>{{ item.filename }}</span>
            </div>
          </td>
          <td>
            <RouterLink
              v-if="!runId"
              :to="{ query: { view: 'reviews', run: item.review.run_id, status } }"
              >{{ item.review.run_name }}</RouterLink
            ><template v-else>{{ item.review.run_name }}</template
            ><small>{{ item.review.model_name }} · {{ item.review.dataset_name }}</small>
          </td>
          <td>误检 {{ item.review.fp }} · 漏检 {{ item.review.fn }}</td>
          <td>
            <NTag
              size="small"
              :type="
                item.review.status === 'pending'
                  ? 'warning'
                  : item.review.status === 'confirmed'
                    ? 'info'
                    : 'success'
              "
              :bordered="false"
              >{{ reviewLabels[item.review.status] }}</NTag
            ><small v-if="item.review.stale">标注更新后需再次复核</small>
          </td>
          <td>
            <RouterLink
              data-open-review
              :to="{
                path: `/projects/${project.id}/annotate`,
                query: {
                  review: item.review.run_id,
                  image: item.id,
                  new_issues_baseline: newIssuesBaseline,
                },
              }"
              >{{ project.archived || !runsModels(project) ? '查看标注' : '打开复核' }}</RouterLink
            >
          </td>
        </tr>
      </tbody></NTable
    >
    <PagePagination
      :page="page"
      :total="result?.total ?? 0"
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
  </section>
</template>
<style scoped>
.review-filters {
  display: flex;
  gap: 12px;
  margin: 16px 0;
}
.review-filters .n-select {
  width: 220px;
}
.review-image {
  display: flex;
  align-items: center;
  gap: 12px;
}
.review-image img {
  width: 64px;
  height: 48px;
  object-fit: contain;
  background: var(--surface-variant);
  border-radius: 4px;
}
td small {
  display: block;
  color: var(--muted);
  margin-top: 4px;
}
</style>
