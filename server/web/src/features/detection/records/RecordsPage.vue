<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { NAlert, NButton, NDatePicker, NInput, NSelect } from 'naive-ui'
import { Search, Settings2, RefreshCw } from '@lucide/vue'
import { request, message } from '../../../lib/http'
import PagePagination from '../../../components/PagePagination.vue'
import type { Page } from '../../projects/api'
import { recordTime } from './api'
import { sessionLabel, stateLabels } from '../api'
import { resultSummary } from '../resultSummary'
import RecordDetail from './RecordDetail.vue'
import RecordPolicyDialog from './RecordPolicyDialog.vue'
import { type RecordSummary } from './api'

const route = useRoute(),
  router = useRouter()
const filters = ref({ product_id: '', station: '', plan: '', state: '', verdict: '' })
const dates = ref<[number, number] | null>(null)
const applied = ref(new URLSearchParams()),
  page = ref(1),
  pageSize = ref(20),
  items = ref<RecordSummary[]>([]),
  total = ref(0)
const loading = ref(false),
  error = ref(''),
  settings = ref(false)
const selected = computed(() =>
  typeof route.query.session === 'string' ? route.query.session : '',
)
let controller: AbortController | undefined
async function load() {
  controller?.abort()
  const current = new AbortController()
  controller = current
  loading.value = true
  error.value = ''
  items.value = []
  total.value = 0
  const query = new URLSearchParams(applied.value)
  query.set('page', String(page.value))
  query.set('page_size', String(pageSize.value))
  try {
    const result = await request<Page<RecordSummary>>(`/detection/records?${query}`, {
      signal: current.signal,
    })
    if (!current.signal.aborted) {
      items.value = result.items
      total.value = result.total
    }
  } catch (cause) {
    if (!current.signal.aborted) error.value = message(cause)
  } finally {
    if (!current.signal.aborted) loading.value = false
  }
}
function search() {
  const query = new URLSearchParams()
  for (const [key, value] of Object.entries(filters.value))
    if (value.trim()) query.set(key, value.trim())
  if (dates.value) {
    query.set('since', new Date(dates.value[0]).toISOString())
    query.set('until', new Date(dates.value[1]).toISOString())
  }
  applied.value = query
  if (page.value !== 1) page.value = 1
  else void load()
}
function open(id: string) {
  void router.replace({ query: { ...route.query, session: id } })
}
function close() {
  const query = { ...route.query }
  delete query.session
  void router.replace({ query })
}
watch([page, pageSize], () => void load(), { immediate: true })
onUnmounted(() => controller?.abort())
</script>
<template>
  <header class="page-header">
    <div>
      <h1>检测记录</h1>
      <p>按产品与工位追溯检测结果，查看关键画面和判定变化。</p>
    </div>
    <div class="actions">
      <NButton :loading="loading" @click="load"><RefreshCw :size="16" />刷新</NButton
      ><NButton @click="settings = true"><Settings2 :size="16" />保存策略</NButton>
    </div>
  </header>
  <form class="record-filters" @submit.prevent="search">
    <div class="record-filter-field">
      <span>产品编号</span>
      <NInput
        v-model:value="filters.product_id"
        placeholder="产品编号（精确匹配）"
        :maxlength="100"
        :input-props="{ 'aria-label': '查询产品编号' }"
      />
    </div>
    <div class="record-filter-field">
      <span>执行工位</span>
      <NInput
        v-model:value="filters.station"
        placeholder="工位名称或编号"
        :maxlength="100"
        :input-props="{ 'aria-label': '查询工位' }"
      />
    </div>
    <div class="record-filter-field">
      <span>检测方案</span>
      <NInput
        v-model:value="filters.plan"
        placeholder="方案名称或编号"
        :maxlength="100"
        :input-props="{ 'aria-label': '查询方案' }"
      />
    </div>
    <div class="record-filter-field">
      <span>会话状态</span>
      <NSelect
        v-model:value="filters.state"
        aria-label="查询会话状态"
        :options="[
          { label: '全部会话状态', value: '' },
          ...Object.entries(stateLabels).map(([value, label]) => ({ value, label })),
        ]"
      />
    </div>
    <div class="record-filter-field">
      <span>检测结果</span>
      <NSelect
        v-model:value="filters.verdict"
        aria-label="查询最终判定"
        :options="[
          { label: '全部检测结果', value: '' },
          { label: '最终通过', value: 'pass' },
          { label: '最终未通过', value: 'fail' },
          { label: '其他结果（含仅记录）', value: 'unjudged' },
        ]"
      />
    </div>
    <div class="record-filter-field">
      <span>开始时间范围</span>
      <NDatePicker
        v-model:value="dates"
        type="datetimerange"
        clearable
        start-placeholder="开始时间"
        end-placeholder="结束时间"
        aria-label="查询开始时间范围"
      />
    </div>
    <div class="record-filter-actions">
      <NButton type="primary" attr-type="submit" :loading="loading"
        ><Search :size="16" />查询</NButton
      >
    </div>
  </form>
  <NAlert v-if="error" type="error" :show-icon="false"
    >{{ error }} <NButton text @click="load">重试</NButton></NAlert
  >
  <div class="records-table">
    <table v-if="items.length">
      <thead>
        <tr>
          <th>产品 / 检测方案</th>
          <th>应用 / 工位</th>
          <th>开始时间</th>
          <th>会话状态</th>
          <th>检测结果</th>
          <th>操作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="item in items" :key="item.id">
          <td>
            <strong>{{ item.product_id || '未填写产品编号' }}</strong
            ><small>{{ item.plan_name }}</small>
          </td>
          <td>
            {{ item.app_name }}<small>{{ item.station_name }}</small>
          </td>
          <td>{{ recordTime(item.created_at) }}</td>
          <td>{{ sessionLabel(item) }}</td>
          <td>
            <span
              class="verdict-label"
              :class="{
                final: item.judgment.scope === 'final',
                pass: item.judgment.scope === 'final' && item.judgment.outcome === 'pass',
                fail: item.judgment.scope === 'final' && item.judgment.outcome === 'fail',
              }"
              >{{
                resultSummary(item.judgment, { state: item.state, historical: true }).title
              }}</span
            ><small>{{
              resultSummary(item.judgment, {
                state: item.state,
                historical: true,
                error: item.error,
              }).detail
            }}</small>
          </td>
          <td><NButton size="small" @click="open(item.id)">查看记录</NButton></td>
        </tr>
      </tbody>
    </table>
    <div v-else class="empty-records">
      {{
        loading ? '正在查询检测记录…' : error ? '记录未能加载，请重试。' : '没有符合条件的检测记录'
      }}
    </div>
  </div>
  <PagePagination
    :page="page"
    :page-size="pageSize"
    :total="total"
    :busy="loading"
    @change="page = $event"
    @size-change="
      ($event) => {
        pageSize = $event
        page = 1
      }
    "
  />
  <RecordDetail v-if="selected" :key="selected" :session-id="selected" @close="close" />
  <RecordPolicyDialog v-if="settings" @close="settings = false" @saved="load" />
</template>
<style scoped>
.actions {
  display: flex;
  gap: 10px;
}
.record-filters {
  display: grid;
  grid-template-columns: repeat(3, minmax(150px, 1fr));
  gap: 16px;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 20px;
  box-shadow: var(--shadow-panel);
  margin-bottom: 18px;
}
.record-filter-field {
  display: grid;
  gap: 7px;
  min-width: 0;
}
.record-filter-field > span {
  font-size: 12px;
  font-weight: 500;
  color: var(--muted);
}
.record-filter-actions {
  grid-column: 1/-1;
  display: flex;
  justify-content: flex-end;
  padding-top: 14px;
  border-top: 1px solid var(--border);
}
.records-table {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  overflow: auto;
  box-shadow: var(--shadow-panel);
  margin-top: 16px;
}
table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12px;
  font-variant-numeric: tabular-nums;
}
th {
  background: var(--surface-soft);
  color: var(--muted);
  text-align: left;
  font-weight: 500;
}
th,
td {
  padding: 14px 16px;
  border-bottom: 1px solid var(--border);
}
td {
  color: var(--text);
}
tbody tr:hover {
  background: var(--surface-soft);
}
tbody tr:last-child td {
  border-bottom: 0;
}
td strong {
  font-weight: 500;
  overflow-wrap: anywhere;
}
td small {
  display: block;
  margin-top: 5px;
  color: var(--muted);
}
.verdict-label {
  display: inline-flex;
  padding: 3px 8px;
  border-radius: 5px;
  color: var(--muted);
  background: var(--surface-variant);
}
.verdict-label.pass {
  color: var(--success);
  background: var(--success-soft);
}
.verdict-label.fail {
  color: var(--danger);
  background: var(--danger-soft);
}
.empty-records {
  padding: 70px 20px;
  text-align: center;
  color: var(--muted);
  font-size: 13px;
}
</style>
