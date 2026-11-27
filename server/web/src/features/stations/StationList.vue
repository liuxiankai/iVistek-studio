<script setup lang="ts">
import { computed, onUnmounted, ref, watch, toRaw } from 'vue'
import { NButton, NAlert, NTag, useMessage } from 'naive-ui'
import { Monitor, Settings2, History, RefreshCw, Video, Plus, Cable, Activity } from '@lucide/vue'
import { message, request } from '../../lib/http'
import type { Page } from '../projects/api'
import PagePagination from '../../components/PagePagination.vue'
import StationConfiguration from './StationConfiguration.vue'
import StationHistory from './StationHistory.vue'
import StationPreview from './StationPreview.vue'
import StationOnboarding from './StationOnboarding.vue'
import StationCommunication from './StationCommunication.vue'
import StationDiagnostics from './StationDiagnostics.vue'
import { configLabels, stateLabels, type Station } from './api'

const toast = useMessage()
const items = ref<Station[]>([]),
  selected = ref(''),
  sourceId = ref(''),
  page = ref(1),
  pageSize = ref(20),
  total = ref(0),
  error = ref(''),
  loading = ref(true)
const editing = ref<Station | null>(null),
  communication = ref(false),
  diagnostics = ref(false),
  history = ref(false),
  onboarding = ref(false)
const station = computed(() => items.value.find((item) => item.id === selected.value))
const source = computed(() => station.value?.sources.find((item) => item.id === sourceId.value))
let timer: ReturnType<typeof setTimeout> | undefined
let controller: AbortController | undefined
let disposed = false
async function load() {
  clearTimeout(timer)
  controller?.abort()
  const current = new AbortController()
  controller = current
  try {
    const result = await request<Page<Station>>(
      `/stations?page=${page.value}&page_size=${pageSize.value}`,
      {
        signal: current.signal,
        timeoutMs: 5000,
      },
    )
    if (current.signal.aborted) return
    items.value = result.items
    total.value = result.total
    error.value = ''
    if (!items.value.some((item) => item.id === selected.value))
      selected.value = items.value[0]?.id ?? ''
  } catch (cause) {
    if (!current.signal.aborted) {
      error.value = message(cause)
      items.value = items.value.map((item) => ({ ...item, online: false, config_state: 'offline' }))
    }
  } finally {
    if (!current.signal.aborted && !disposed) {
      loading.value = false
      timer = setTimeout(() => void load(), 2000)
    }
  }
}
function edit() {
  if (station.value) editing.value = structuredClone(toRaw(station.value))
}
function configureConnected(value: Station) {
  onboarding.value = false
  editing.value = structuredClone(toRaw(value))
  void load()
}
function saved(value: Station) {
  items.value = items.value.map((item) => (item.id === value.id ? value : item))
  editing.value = null
  toast.success(value.online ? '配置已保存，等待工位应用。' : '配置已保存，工位上线后自动应用。')
  void load()
}
watch(
  () => station.value?.sources,
  (sources) => {
    if (!sources?.some((item) => item.id === sourceId.value))
      sourceId.value = sources?.[0]?.id ?? ''
  },
)
watch(selected, () => {
  sourceId.value = station.value?.sources[0]?.id ?? ''
  history.value = false
  communication.value = false
  diagnostics.value = false
})
watch([page, pageSize], () => void load(), { immediate: true })
onUnmounted(() => {
  disposed = true
  controller?.abort()
  clearTimeout(timer)
})
</script>
<template>
  <header class="page-header">
    <div>
      <h1>工位管理</h1>
      <p>连接工位电脑，配置视频来源并查看现场画面。</p>
    </div>
    <div class="station-actions">
      <NButton @click="load"><RefreshCw :size="16" />刷新</NButton>
      <NButton type="primary" @click="onboarding = true"><Plus :size="16" />接入工位</NButton>
    </div>
  </header>
  <NAlert v-if="error" type="error" :show-icon="false" class="feedback" role="alert"
    >{{ error }} 正在重新连接。</NAlert
  >
  <div v-if="loading" class="loading-state">正在加载工位…</div>
  <div v-else-if="!items.length && !error" class="empty-state">
    <Monitor :size="38" :stroke-width="1.3" />
    <h2>连接第一台工位</h2>
    <p>启动工位端并连接本平台后，工位会自动出现在这里。</p>
    <p>点击右上角“接入工位”，按引导启动本机工位或配置另一台工位电脑。</p>
  </div>
  <div v-else-if="items.length" class="stations-workspace">
    <aside class="station-picker">
      <div class="picker-title">
        已注册工位 <span>{{ total }}</span>
      </div>
      <button
        v-for="item in items"
        :key="item.id"
        :class="['station-item', { selected: item.id === selected }]"
        @click="selected = item.id"
      >
        <Monitor :size="18" />
        <div>
          <strong>{{ item.name }}</strong
          ><small>{{ item.hostname || item.id }}</small>
        </div>
        <span
          :class="['connection-dot', { online: item.online }]"
          :title="item.online ? '在线' : '离线'"
        /></button
      ><PagePagination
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
    </aside>
    <section v-if="station" class="station-detail">
      <div class="station-summary">
        <div class="station-title">
          <h2>{{ station.name }}</h2>
          <NTag :type="station.online ? 'success' : 'default'" size="small" :bordered="false">{{
            station.online ? '在线' : '离线'
          }}</NTag
          ><NTag v-if="!station.enabled" size="small">已停用</NTag>
        </div>
        <div class="station-actions">
          <NButton @click="communication = true"><Cable :size="15" />现场通信</NButton>
          <NButton @click="diagnostics = true"><Activity :size="15" />联调与诊断</NButton>
          <NButton @click="history = true"><History :size="15" />配置历史</NButton
          ><NButton @click="edit"><Settings2 :size="15" />配置工位</NButton>
        </div>
        <p>{{ station.id }} · {{ station.hostname }} · {{ station.os }}</p>
        <div class="configuration-state">
          <span :class="{ 'state-error': station.config_state === 'error' }">{{
            configLabels[station.config_state]
          }}</span
          ><span>平台版本 {{ station.revision }} / 工位已应用 {{ station.applied_revision }}</span
          ><span v-if="!station.online && station.last_seen"
            >最近连接 {{ new Date(station.last_seen * 1000).toLocaleString() }}</span
          >
        </div>
      </div>
      <NAlert v-if="station.config_error" type="error" :show-icon="false">{{
        station.config_error
      }}</NAlert>
      <div v-if="!station.sources.length" class="station-no-sources">
        <Video :size="28" />
        <h3>添加视频来源</h3>
        <p>支持工位本地视频文件和 RTSP 摄像头，可为一个工位配置多路视频。</p>
        <NButton type="primary" @click="edit">配置视频源</NButton>
      </div>
      <template v-else
        ><div class="source-tabs">
          <button
            v-for="item in station.sources"
            :key="item.id"
            :class="{ active: sourceId === item.id }"
            @click="sourceId = item.id"
          >
            <Video :size="15" /><span>{{ item.name }}</span
            ><small>{{
              !item.enabled
                ? '已停用'
                : !station.online
                  ? '工位离线'
                  : station.config_state !== 'applied'
                    ? '等待配置'
                    : stateLabels[
                        station.statuses.find((status) => status.source_id === item.id)?.state ??
                          'idle'
                      ]
            }}</small>
          </button>
        </div>
        <StationPreview
          v-if="source"
          :key="`${station.id}:${source.id}`"
          :station="station"
          :source="source"
      /></template>
      <p class="station-note">
        配置已应用表示工位已接收设置；视频连接情况在打开预览后确认。需要运行模型时，请进入检测应用。
      </p>
    </section>
  </div>
  <StationConfiguration v-if="editing" :station="editing" @close="editing = null" @saved="saved" />
  <StationHistory v-if="history && station" :station-id="station.id" @close="history = false" />
  <StationDiagnostics
    v-if="diagnostics && station"
    :station-id="station.id"
    :station-name="station.name"
    @close="diagnostics = false"
  />
  <StationCommunication
    v-if="communication && station"
    :station-id="station.id"
    :station-name="station.name"
    @close="communication = false"
  />
  <StationOnboarding
    v-if="onboarding"
    @close="onboarding = false"
    @configure="configureConnected"
  />
</template>
<style scoped>
.stations-workspace {
  display: grid;
  grid-template-columns: 224px minmax(0, 1fr);
  gap: 20px;
  align-items: start;
}
.station-picker {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 10px;
  box-shadow: var(--shadow-panel);
  position: sticky;
  top: 20px;
  max-height: calc(100dvh - 40px);
  overflow: auto;
  scrollbar-width: thin;
}
.picker-title {
  padding: 8px 10px 16px;
  color: var(--muted);
  font-size: 12px;
  display: flex;
  justify-content: space-between;
}
.station-item {
  display: flex;
  width: 100%;
  align-items: center;
  gap: 10px;
  padding: 14px 10px;
  background: transparent;
  border: 0;
  border-radius: 6px;
  color: var(--text-secondary);
  text-align: left;
  cursor: pointer;
}
.station-item.selected {
  background: var(--accent-soft);
  color: var(--accent);
  box-shadow: inset 3px 0 var(--accent);
}
.station-item:not(.selected):hover {
  background: var(--surface-soft);
}
.station-item div {
  flex: 1;
  min-width: 0;
}
.station-item strong,
.station-item small {
  display: block;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.station-item strong {
  font-weight: 500;
}
.station-item small {
  margin-top: 4px;
  color: var(--subtle);
  font-size: 11px;
}
.connection-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--border-strong);
}
.connection-dot.online {
  background: var(--success);
}
.station-detail {
  display: grid;
  gap: 18px;
  min-width: 0;
  padding: 22px;
  border: 1px solid var(--border);
  border-radius: var(--radius);
  background: var(--surface);
  box-shadow: var(--shadow-panel);
}
.station-summary {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  padding-bottom: 18px;
  border-bottom: 1px solid var(--border);
}
.station-actions {
  margin-left: auto;
  flex-wrap: wrap;
}
.station-title,
.station-actions {
  display: flex;
  align-items: center;
  gap: 10px;
}
h2 {
  font-size: 20px;
  margin: 0;
}
.station-summary p {
  margin: 0;
  color: var(--muted);
  font-size: 12px;
  width: 100%;
}
.configuration-state {
  width: 100%;
  display: flex;
  gap: 18px;
  font-size: 12px;
  color: var(--muted);
  padding: 12px 14px;
  margin-top: 6px;
  background: var(--surface-soft);
  border-radius: 8px;
}
.configuration-state span:first-child {
  color: var(--accent);
}
.configuration-state .state-error {
  color: var(--danger);
}
.source-tabs {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}
.source-tabs button {
  display: flex;
  align-items: center;
  gap: 8px;
  border: 1px solid var(--border);
  background: var(--surface);
  border-radius: 6px;
  padding: 10px 12px;
  color: var(--text-secondary);
  cursor: pointer;
}
.source-tabs button.active {
  border-color: var(--accent-border);
  color: var(--accent);
  background: var(--accent-soft);
}
.source-tabs small {
  color: var(--subtle);
}
.station-note {
  color: var(--subtle);
  font-size: 12px;
  margin: 0;
}
.station-no-sources {
  padding: 70px 24px;
  text-align: center;
  border: 1px dashed var(--border);
  border-radius: 10px;
  color: var(--muted);
}
.station-no-sources h3 {
  color: var(--text);
  font-size: 16px;
}
</style>
