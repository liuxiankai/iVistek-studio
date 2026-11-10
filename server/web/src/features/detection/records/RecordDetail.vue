<script setup lang="ts">
import { onMounted, onUnmounted, ref } from 'vue'
import { RouterLink } from 'vue-router'
import { NAlert, NButton, NTag } from 'naive-ui'
import AppDialog from '../../../components/AppDialog.vue'
import PagePagination from '../../../components/PagePagination.vue'
import { request, message } from '../../../lib/http'
import { recordTime } from './api'
import { type Session, type DetectionResult, sessionLabel } from '../api'
import DetectionViewer from '../DetectionViewer.vue'
import JudgmentSummary from '../JudgmentSummary.vue'
import SceneResult from '../plugins/SceneResult.vue'
import { type EvidencePage, reasonLabels, outcomeLabels } from './api'

const props = defineProps<{ sessionId: string }>()
const emit = defineEmits<{ close: [] }>()
const endReasons: Record<string, string> = {
  completed: '插件已完成判定',
  stopped: '手动停止',
  replaced: '被新检测接替',
  timeout: '达到检测时长上限',
  failed: '运行异常',
  shutdown: '平台关闭',
  restart: '平台重启',
  source_ended: '视频播放结束',
}
const session = ref<Session>(),
  events = ref<EvidencePage>(),
  page = ref(1),
  selected = ref<number>(),
  result = ref<DetectionResult | null>(null)
const error = ref(''),
  frameError = ref(''),
  loading = ref(false)
let listController: AbortController | undefined, frameController: AbortController | undefined
async function select(id: number) {
  frameController?.abort()
  const controller = new AbortController()
  frameController = controller
  selected.value = id
  result.value = null
  frameError.value = ''
  try {
    const response = await request<{ result: DetectionResult }>(
      `/detection/records/${encodeURIComponent(props.sessionId)}/evidence/${id}`,
      { signal: controller.signal },
    )
    if (!controller.signal.aborted) result.value = response.result
  } catch (cause) {
    if (!controller.signal.aborted) frameError.value = message(cause)
  }
}
async function load() {
  listController?.abort()
  frameController?.abort()
  const controller = new AbortController()
  listController = controller
  loading.value = true
  error.value = ''
  result.value = null
  selected.value = undefined
  events.value = undefined
  frameError.value = ''
  try {
    const [record, evidence] = await Promise.all([
      request<Session>(`/detection/sessions/${encodeURIComponent(props.sessionId)}`, {
        signal: controller.signal,
      }),
      request<EvidencePage>(
        `/detection/records/${encodeURIComponent(props.sessionId)}/evidence?page=${page.value}`,
        {
          signal: controller.signal,
        },
      ),
    ])
    if (controller.signal.aborted) return
    session.value = record
    events.value = evidence
    if (evidence.items[0]) void select(evidence.items[0].id)
  } catch (cause) {
    if (!controller.signal.aborted) {
      session.value = undefined
      error.value = message(cause)
    }
  } finally {
    if (!controller.signal.aborted) loading.value = false
  }
}
function paginate(value: number) {
  page.value = value
  void load()
}
onMounted(() => void load())
onUnmounted(() => {
  listController?.abort()
  frameController?.abort()
})
</script>
<template>
  <AppDialog title="检测记录详情" wide @close="emit('close')">
    <div class="record-detail">
      <div class="detail-toolbar">
        <span>历史记录 · 不代表当前现场状态</span
        ><NButton size="small" :loading="loading" @click="load">刷新记录</NButton>
      </div>
      <NAlert v-if="error" type="error" :show-icon="false">{{ error }}</NAlert>
      <template v-if="session">
        <div class="metadata">
          <span
            >产品编号<strong>{{
              session.context.product_id || session.context.external_trigger?.product_id || '未填写'
            }}</strong></span
          >
          <span
            >应用 / 方案<strong
              >{{ session.context.name }} / {{ session.context.plan_name || '默认方案' }}</strong
            ></span
          >
          <span
            >工位<strong>{{ session.context.station_name }}</strong></span
          >
          <span
            >模型 / 插件<strong
              >{{ session.context.model_name }} / {{ session.context.plugin_name }}
              {{ session.context.plugin_version }}</strong
            ></span
          >
          <span
            >开始时间<strong>{{ recordTime(session.created_at) }}</strong></span
          >
          <span
            >结束时间<strong>{{
              session.ended_at ? recordTime(session.ended_at) : '未记录（进行中或旧版记录）'
            }}</strong></span
          >
          <span
            >会话状态<strong>{{ sessionLabel(session) }}</strong></span
          >
          <span
            >结束原因<strong>{{
              session.error || endReasons[session.end_reason ?? ''] || '未记录或尚未结束'
            }}</strong></span
          >
          <span class="wide"
            >请求编号<strong>{{
              session.context.external_trigger?.request_id || session.request_id || '未记录'
            }}</strong></span
          >
          <span class="wide"
            >会话编号<strong>{{ session.id }}</strong></span
          >
          <span
            >配置版本<strong
              >应用 v{{ session.app_revision }} / 工位 v{{ session.station_revision }}</strong
            ></span
          >
          <span
            >检测项<strong>{{ session.context.inspection_item || '未填写' }}</strong></span
          >
        </div>
        <JudgmentSummary :value="session.judgment" historical />
        <p v-if="session.replaced_by_session_id">
          已被新检测接替：{{ session.replaced_by_session_id }}
          <RouterLink
            :to="{ path: '/detection-records', query: { session: session.replaced_by_session_id } }"
            >查看接替记录</RouterLink
          >
        </p>
        <p v-if="events">
          已处理 {{ session.processed }} 帧，累计保存 {{ events.saved }} 条关键记录，当前保留
          {{ events.total }} 条。以下为抽样快照，并非完整事件或录像。
        </p>
        <NAlert v-if="events && events.saved > events.total" type="warning" :show-icon="false"
          >部分关键记录已按保存策略清理；不能用剩余画面推断完整过程。</NAlert
        >
        <div v-if="events?.items.length" class="evidence-layout">
          <aside class="timeline" aria-label="关键记录列表">
            <button
              v-for="event in events.items"
              :key="event.id"
              :class="{ selected: selected === event.id }"
              @click="select(event.id)"
            >
              <strong
                >{{ reasonLabels[event.reason] ?? event.reason }} · 帧 {{ event.sequence }}</strong
              >
              <span>{{ recordTime(event.created_at) }}</span
              ><span
                >{{ outcomeLabels[event.outcome] ?? event.outcome }} ·
                {{ event.has_image ? '含画面' : '仅结果' }}</span
              >
              <small>{{ event.message }}</small>
            </button>
          </aside>
          <div class="evidence-content">
            <NTag :bordered="false" size="small">选中时刻的历史证据</NTag>
            <NAlert v-if="frameError" type="error" :show-icon="false">{{ frameError }}</NAlert>
            <DetectionViewer
              :result="result"
              :categories="session.context.categories"
              :active="false"
              :error="frameError || (!result ? '正在读取关键记录…' : '')"
              historical
            />
            <JudgmentSummary v-if="result" :value="result.judgment" historical />
            <div v-if="result" class="counts" aria-label="历史类别数量">
              <span v-for="category in session.context.categories" :key="category.id"
                >{{ category.description || category.name }}：{{
                  result.scene.counts[category.id] ?? 0
                }}</span
              >
            </div>
            <SceneResult v-if="result" :session="session" :result="result" historical />
          </div>
        </div>
        <NAlert v-else-if="events" type="info" :show-icon="false"
          >暂无保留的关键记录。可能尚未产生结果、保存已关闭、记录已清理，或检测发生在此功能启用前。下方仅展示会话末帧摘要，没有历史画面。</NAlert
        >
        <SceneResult
          v-if="events && !events.total && session.last_result.scene"
          :session="session"
          :result="session.last_result"
          historical
        />
        <PagePagination
          v-if="events"
          :page="page"
          :page-size="events.page_size"
          :total="events.total"
          :busy="loading"
          @change="paginate"
        />
      </template>
    </div>
    <div class="dialog-footer"><NButton @click="emit('close')">关闭</NButton></div>
  </AppDialog>
</template>
<style scoped>
.record-detail {
  max-height: calc(100dvh - 200px);
  overflow-y: auto;
  padding: 20px 24px;
  display: grid;
  gap: 16px;
}
.detail-toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  color: #748094;
  font-size: 12px;
}
.metadata {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px 20px;
  font-size: 12px;
}
.metadata span {
  display: grid;
  gap: 5px;
  color: #748094;
  min-width: 0;
}
.metadata strong {
  color: #34445a;
  font-weight: 500;
  overflow-wrap: anywhere;
}
.metadata .wide {
  grid-column: 1 / -1;
}
.evidence-layout {
  display: grid;
  grid-template-columns: 220px minmax(0, 1fr);
  gap: 16px;
  align-items: start;
}
.timeline {
  max-height: 650px;
  overflow-y: auto;
  display: grid;
  gap: 8px;
}
.timeline button {
  text-align: left;
  border: 1px solid #e2e8f0;
  background: #fff;
  border-radius: 6px;
  padding: 12px;
  display: grid;
  gap: 6px;
  cursor: pointer;
  color: #607087;
  font: inherit;
  font-size: 12px;
}
.timeline button.selected {
  border-color: #3678db;
  background: #f0f6ff;
}
.timeline strong {
  color: #34445a;
  font-weight: 500;
}
.timeline small {
  line-height: 1.5;
  overflow-wrap: anywhere;
}
.evidence-content {
  display: grid;
  gap: 12px;
  min-width: 0;
}
.counts {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  font-size: 12px;
  color: #607087;
}
p {
  font-size: 12px;
  color: #748094;
  line-height: 1.7;
  margin: 0;
  overflow-wrap: anywhere;
}
</style>
