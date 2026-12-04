<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import { NAlert, NButton, NSelect } from 'naive-ui'
import { ArrowRight, ChevronRight } from '@lucide/vue'
import PagePagination from '../../components/PagePagination.vue'
import { message, request } from '../../lib/http'
import { imageUrl, projectPath } from '../projects/api'
import ComparisonImageDialog from './ComparisonImageDialog.vue'
import { outcomeLabels, type Comparison, type ReviewOutcome, type ReviewedComparison } from './api'

const props = defineProps<{ projectId: string; comparison: Comparison }>()
const emit = defineEmits<{ close: [] }>()
const kind = ref<'all' | 'remaining' | ReviewOutcome>('all')
const page = ref(1),
  pageSize = ref(24)
const result = ref<ReviewedComparison | null>(null),
  busy = ref(true),
  error = ref('')
const opened = ref('')
const index = computed(
  () => result.value?.images.items.findIndex((i) => i.image_id === opened.value) ?? -1,
)
const total = computed(() =>
  Object.values(result.value?.counts ?? {}).reduce((sum, n) => sum + n, 0),
)
const filters = computed(() => [
  { value: 'all', label: '全部样本' },
  { value: 'remaining', label: '仍有误检或漏检' },
  ...Object.entries(outcomeLabels).map(([value, label]) => ({ value, label })),
])
let controller: AbortController | undefined
async function load() {
  controller?.abort()
  const current = new AbortController()
  controller = current
  busy.value = true
  error.value = ''
  opened.value = ''
  const query = new URLSearchParams({
    baseline: props.comparison.baseline.id,
    kind: kind.value,
    page: String(page.value),
    page_size: String(pageSize.value),
  })
  try {
    const data = await request<ReviewedComparison>(
      `${projectPath(props.projectId)}/validations/${props.comparison.candidate.id}/review-comparison?${query}`,
      { signal: current.signal },
    )
    if (current.signal.aborted) return
    result.value = data
    page.value = Math.min(page.value, Math.max(1, Math.ceil(data.images.total / pageSize.value)))
  } catch (cause) {
    if (!current.signal.aborted) error.value = message(cause)
  } finally {
    if (!current.signal.aborted) busy.value = false
  }
}
watch([kind, page, pageSize], load, { immediate: true })
onUnmounted(() => controller?.abort())
</script>
<template>
  <section class="reviewed-samples" aria-label="标注无误样本对比" :aria-busy="busy">
    <header class="panel-heading">
      <div>
        <h3>复核后的模型表现</h3>
        <p v-if="result && !error && total">
          可对比 {{ total }} 张 · 当前无误检漏检 {{ result.counts.clear }} 张 · 仍有问题
          {{ total - result.counts.clear }} 张
        </p>
      </div>
      <NSelect
        v-model:value="kind"
        aria-label="复核样本变化筛选"
        class="outcome-filter"
        :options="filters"
        :disabled="!!result && !total && !error"
        @update:value="page = 1"
      />
    </header>
    <NAlert v-if="error" type="error" :show-icon="false" role="alert">
      {{ error }} <NButton size="tiny" @click="load">重新加载</NButton>
    </NAlert>
    <p v-else-if="busy" class="empty-state" role="status">正在读取复核样本…</p>
    <template v-else-if="result">
      <div
        v-if="result.images.items.length"
        class="sample-table"
        role="table"
        aria-label="逐图误检漏检变化"
      >
        <div class="row table-head" role="row">
          <span role="columnheader">图片</span><span role="columnheader">误检 · 基准 → 当前</span
          ><span role="columnheader">漏检 · 基准 → 当前</span><span role="columnheader">变化</span
          ><span role="columnheader"></span>
        </div>
        <div v-for="item in result.images.items" :key="item.image_id" class="row sample" role="row">
          <div role="cell" class="sample-name">
            <img
              :src="imageUrl(projectId, item.image_id, 'thumbnail')"
              alt=""
              loading="lazy"
            /><strong>{{ item.filename }}</strong>
          </div>
          <div v-for="metric in ['fp', 'fn'] as const" :key="metric" role="cell" class="numbers">
            <span>{{ item.baseline[metric] }}</span
            ><ArrowRight :size="13" aria-hidden="true" /><b
              :class="{
                down: item.candidate[metric] < item.baseline[metric],
                up: item.candidate[metric] > item.baseline[metric],
              }"
              >{{ item.candidate[metric] }}</b
            >
          </div>
          <div role="cell">
            <span class="outcome" :class="item.outcome">{{ outcomeLabels[item.outcome] }}</span>
          </div>
          <div role="cell">
            <NButton text :aria-label="'并排查看 ' + item.filename" @click="opened = item.image_id"
              >并排查看<ChevronRight :size="14"
            /></NButton>
          </div>
        </div>
      </div>
      <p v-else class="empty-state">
        {{
          total
            ? '该筛选下没有图片。'
            : result.excluded
              ? '已确认的图片都在本次验证范围外，或冻结标注已有变化。'
              : '暂无标注无误的样本。在来源验证的问题复核中确认标注后，即可在这里比较。'
        }}
      </p>
      <p v-if="result.excluded && total" class="muted">
        另有 {{ result.excluded }} 张已确认图片因验证范围或标注变化未纳入。
      </p>
      <PagePagination
        v-if="result.images.total > 12"
        :page="page"
        :total="result.images.total"
        :page-size="pageSize"
        :busy="busy"
        @change="page = $event"
        @size-change="
          (size) => {
            pageSize = size
            page = 1
          }
        "
      />
      <footer>
        <span>复核来源</span
        ><RouterLink
          v-for="source in result.sources"
          :key="source.id"
          :to="{
            path: `/projects/${projectId}/validation`,
            query: { view: 'reviews', run: source.id, status: 'confirmed' },
          }"
          @click="emit('close')"
          >{{ source.name }}</RouterLink
        >
      </footer>
    </template>
  </section>
  <ComparisonImageDialog
    v-if="opened && result"
    :project-id="projectId"
    :comparison="comparison"
    :image-id="opened"
    :previous="index > 0"
    :next="index >= 0 && index + 1 < result.images.items.length"
    @close="opened = ''"
    @navigate="opened = result.images.items[index + $event]?.image_id ?? opened"
  />
</template>
<style scoped>
.reviewed-samples {
  padding: 18px 0 4px;
}
.outcome-filter {
  width: 178px;
}
.sample-table {
  border-block: 1px solid var(--border);
  margin: 14px 0;
}
.row {
  display: grid;
  grid-template-columns: minmax(180px, 2.4fr) 1fr 1fr minmax(118px, 1fr) 80px;
  align-items: center;
  gap: 14px;
  padding: 9px 12px;
}
.table-head {
  background: var(--surface-soft);
  color: var(--muted);
  font-size: 12px;
}
.sample + .sample {
  border-top: 1px solid var(--border);
}
.sample-name,
.numbers,
footer {
  display: flex;
  align-items: center;
  gap: 10px;
}
.sample-name {
  min-width: 0;
}
.sample-name img {
  width: 62px;
  height: 44px;
  object-fit: contain;
  border-radius: 4px;
  background: var(--surface-variant);
}
.sample-name strong {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-weight: 500;
}
.numbers {
  color: var(--muted);
  font-variant-numeric: tabular-nums;
}
.numbers b {
  color: var(--text);
}
.numbers .down,
.outcome.clear,
.outcome.improved {
  color: var(--success);
}
.numbers .up,
.outcome.worse {
  color: var(--danger);
}
.outcome {
  font-size: 12px;
}
footer {
  margin-top: 16px;
  color: var(--muted);
  font-size: 12px;
  flex-wrap: wrap;
}
</style>
