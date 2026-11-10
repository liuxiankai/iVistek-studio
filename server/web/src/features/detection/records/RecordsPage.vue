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
import RecordDetail from './RecordDetail.vue'
import RecordPolicyDialog from './RecordPolicyDialog.vue'
import { type RecordSummary, outcomeLabels } from './api'

const route = useRoute(),
  router = useRouter()
const filters = ref({ product_id: '', station: '', plan: '', state: '', verdict: '' })
const dates = ref<[number, number] | null>(null)
const applied = ref(new URLSearchParams()),
  page = ref(1),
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
watch(page, () => void load(), { immediate: true })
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
    <NInput
      v-model:value="filters.product_id"
      placeholder="产品编号（精确匹配）"
      :maxlength="100"
      :input-props="{ 'aria-label': '查询产品编号' }"
    />
    <NInput
      v-model:value="filters.station"
      placeholder="工位名称或编号"
      :maxlength="100"
      :input-props="{ 'aria-label': '查询工位' }"
    />
    <NInput
      v-model:value="filters.plan"
      placeholder="方案名称或编号"
      :maxlength="100"
      :input-props="{ 'aria-label': '查询方案' }"
    />
    <NSelect
      v-model:value="filters.state"
      aria-label="查询会话状态"
      :options="[
        { label: '全部会话状态', value: '' },
        ...Object.entries(stateLabels).map(([value, label]) => ({ value, label })),
      ]"
    />
    <NSelect
      v-model:value="filters.verdict"
      aria-label="查询最终判定"
      :options="[
        { label: '全部判定', value: '' },
        { label: '最终通过', value: 'pass' },
        { label: '最终未通过', value: 'fail' },
        { label: '无最终判定', value: 'unjudged' },
      ]"
    />
    <NDatePicker
      v-model:value="dates"
      type="datetimerange"
      clearable
      start-placeholder="开始时间"
      end-placeholder="结束时间"
      aria-label="查询开始时间范围"
    />
    <NButton type="primary" attr-type="submit" :loading="loading"
      ><Search :size="16" />查询</NButton
    >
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
          <th>判定性质</th>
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
            <span :class="{ final: item.judgment.scope === 'final' }">{{
              item.judgment.scope === 'final' ? '最终判定' : '无最终判定'
            }}</span
            ><small v-if="item.judgment.scope === 'historical'"
              >末次观测：{{ outcomeLabels[item.judgment.outcome] }}</small
            ><small v-else-if="item.judgment.scope === 'final'">{{
              outcomeLabels[item.judgment.outcome]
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
    :page-size="20"
    :total="total"
    :busy="loading"
    @change="page = $event"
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
  gap: 12px;
  background: white;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  padding: 18px;
  margin-bottom: 18px;
}
.record-filters > :last-child {
  width: fit-content;
}
.records-table {
  background: white;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  overflow: hidden;
  margin-top: 16px;
}
table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12px;
}
th {
  background: #f8fafc;
  color: #748094;
  text-align: left;
  font-weight: 500;
}
th,
td {
  padding: 14px 16px;
  border-bottom: 1px solid #edf0f5;
}
td {
  color: #34445a;
}
td strong {
  font-weight: 500;
  overflow-wrap: anywhere;
}
td small {
  display: block;
  margin-top: 5px;
  color: #748094;
}
.final {
  color: #3678db;
}
.empty-records {
  padding: 70px 20px;
  text-align: center;
  color: #748094;
  font-size: 13px;
}
</style>
