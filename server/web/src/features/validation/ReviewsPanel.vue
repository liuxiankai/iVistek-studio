<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { NAlert, NButton, NSelect, NTable, NTag } from 'naive-ui'
import { RefreshCw } from '@lucide/vue'
import PagePagination from '../../components/PagePagination.vue'
import { request, message } from '../../lib/http'
import { imageUrl, projectPath, type Project } from '../projects/api'
import { reviewLabels, type ReviewPage } from './api'
const props = defineProps<{ project: Project }>()
const route = useRoute(),
  router = useRouter()
const status = ref('pending'),
  page = ref(1),
  pageSize = ref(48),
  result = ref<ReviewPage | null>(null),
  loading = ref(false),
  error = ref('')
const runId = computed(() => (typeof route.query.run === 'string' ? route.query.run : ''))
let controller: AbortController | undefined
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
  try {
    const value = await request<ReviewPage>(`${projectPath(props.project.id)}/reviews?${query}`, {
      signal: current.signal,
    })
    if (!current.signal.aborted) result.value = value
  } catch (cause) {
    if (!current.signal.aborted) error.value = message(cause)
  } finally {
    if (!current.signal.aborted) loading.value = false
  }
}
watch(
  runId,
  () => {
    page.value = 1
    void load()
  },
  { immediate: true },
)
onUnmounted(() => controller?.abort())
function filterChanged() {
  page.value = 1
  void load()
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
        <h3>问题复核</h3>
        <p>
          待复核 {{ result?.counts.pending ?? 0 }} 张 · 已复核
          {{ result?.counts.resolved ?? 0 }} 张。人工确认标注，保留模型问题来源。
        </p>
      </div>
      <div class="project-header-actions">
        <NButton :loading="loading" @click="load"><RefreshCw :size="14" />刷新复核列表</NButton
        ><RouterLink :to="`/projects/${project.id}/datasets`">创建后续数据集版本</RouterLink>
      </div>
    </header>
    <NAlert type="info" :show-icon="false" class="feedback"
      >模型误检或漏检不一定是标注错误。打开图片复核后，可标记“标注无误”或“标注已修正”。后续再次修改标注时，该图片会重新进入待复核。</NAlert
    >
    <div class="review-filters">
      <NSelect
        v-model:value="status"
        aria-label="复核状态筛选"
        :options="[
          { value: 'pending', label: '待复核' },
          { value: 'resolved', label: '已复核' },
          { value: 'all', label: '全部复核记录' },
        ]"
        @update:value="filterChanged"
      /><NButton v-if="runId" @click="router.replace({ query: { view: 'reviews' } })"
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
        <tr v-for="item in result?.items ?? []" :key="`${item.review.run_id}-${item.id}`">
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
            {{ item.review.run_name
            }}<small>{{ item.review.model_name }} · {{ item.review.dataset_name }}</small>
          </td>
          <td>误检 {{ item.review.fp }} · 漏检 {{ item.review.fn }}</td>
          <td>
            <NTag
              size="small"
              :type="item.review.status === 'pending' ? 'warning' : 'success'"
              :bordered="false"
              >{{ reviewLabels[item.review.status] }}</NTag
            ><small v-if="item.review.stale">标注更新后需再次复核</small>
          </td>
          <td>
            <RouterLink
              :to="{
                path: `/projects/${project.id}/annotate`,
                query: { review: item.review.run_id, image: item.id },
              }"
              >{{ project.archived ? '查看标注' : '打开复核' }}</RouterLink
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
