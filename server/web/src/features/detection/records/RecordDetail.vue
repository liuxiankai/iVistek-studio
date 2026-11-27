<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { RouterLink } from 'vue-router'
import { NAlert, NButton, NTag } from 'naive-ui'
import { Expand, Image } from '@lucide/vue'
import EvidenceImageDialog from './EvidenceImageDialog.vue'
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
  pageSize = ref(20),
  selected = ref<number>(),
  result = ref<DetectionResult | null>(null)
const expanded = ref(false)
const selectedEvent = computed(() =>
  events.value?.items.find((event) => event.id === selected.value),
)
const error = ref(''),
  frameError = ref(''),
  loading = ref(false)
let listController: AbortController | undefined, frameController: AbortController | undefined
async function select(id: number) {
  frameController?.abort()
  const controller = new AbortController()
  frameController = controller
  expanded.value = false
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
  expanded.value = false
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
        `/detection/records/${encodeURIComponent(props.sessionId)}/evidence?page=${page.value}&page_size=${pageSize.value}`,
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
  <AppDialog title="检测记录详情" wide :busy="expanded" @close="emit('close')">
    <div class="record-detail">
      <div class="detail-toolbar">
        <span>历史记录 · 不代表当前现场状态</span
        ><NButton size="small" :loading="loading" @click="load">刷新记录</NButton>
      </div>
      <NAlert v-if="error" type="error" :show-icon="false">{{ error }}</NAlert>
      <template v-if="session">
        <header class="record-heading">
          <div>
            <span class="eyebrow">产品编号</span>
            <h2>
              {{
                session.context.product_id ||
                session.context.external_trigger?.product_id ||
                '未填写产品编号'
              }}
            </h2>
            <p>
              {{ session.context.name }} / {{ session.context.plan_name || '默认方案' }} ·
              {{ session.context.station_name }}
            </p>
          </div>
          <JudgmentSummary
            :value="session.judgment"
            :state="session.state"
            :error="session.error"
            compact-verdict
            :result-message="session.last_result.scene?.message"
            historical
          />
        </header>
        <div class="record-facts">
          <span
            >开始时间<strong>{{ recordTime(session.created_at) }}</strong></span
          >
          <span
            >结束时间<strong>{{
              session.ended_at ? recordTime(session.ended_at) : '尚未结束或未记录'
            }}</strong></span
          >
          <span
            >处理帧数<strong>{{ session.processed }}</strong></span
          >
          <span
            >保留关键记录<strong>{{ events?.total ?? '—' }} 条</strong></span
          >
        </div>
        <NAlert v-if="events && events.saved > events.total" type="warning" :show-icon="false"
          >部分关键记录已按保存策略清理；不能用剩余画面推断完整过程。</NAlert
        >
        <div class="record-workspace">
          <aside class="timeline-panel">
            <div class="section-heading">
              <h3>关键时刻</h3>
              <span>{{ events?.total ?? 0 }} 条</span>
            </div>
            <p class="section-note">抽样快照，并非完整事件或录像。</p>
            <div class="timeline" aria-label="关键记录列表">
              <button
                v-for="event in events?.items ?? []"
                :key="event.id"
                :class="{ selected: selected === event.id }"
                @click="select(event.id)"
              >
                <strong
                  >{{ reasonLabels[event.reason] ?? event.reason }} · 帧
                  {{ event.sequence }}</strong
                >
                <span>{{ recordTime(event.created_at) }}</span>
                <span
                  >{{ outcomeLabels[event.outcome] ?? event.outcome }} ·
                  {{ event.has_image ? '含画面' : '仅结果' }}</span
                >
                <small>{{ event.message }}</small>
              </button>
              <p v-if="!events?.items.length" class="empty-note">暂无关键时刻</p>
            </div>
            <PagePagination
              v-if="events && events.total"
              :page="page"
              :page-size="pageSize"
              :total="events.total"
              :busy="loading"
              @change="paginate"
              @size-change="
                ($event) => {
                  pageSize = $event
                  paginate(1)
                }
              "
            />
          </aside>
          <section class="evidence-content">
            <div class="section-heading">
              <h3>历史检测画面</h3>
              <NButton size="small" :disabled="!result?.jpeg_base64" @click="expanded = true"
                ><Expand :size="15" />放大查看</NButton
              >
            </div>
            <p v-if="selectedEvent" class="section-note">
              {{ recordTime(selectedEvent.created_at) }} · 帧 {{ selectedEvent.sequence }} ·
              双击画面放大
            </p>
            <NAlert v-if="frameError" type="error" :show-icon="false">{{ frameError }}</NAlert>
            <DetectionViewer
              v-if="events?.items.length"
              :result="result"
              :categories="session.context.categories"
              :active="false"
              :error="frameError || (!result ? '正在读取关键记录…' : '')"
              historical
              @dblclick="result?.jpeg_base64 && (expanded = true)"
            />
            <div v-else class="empty-evidence">
              <Image :size="36" :stroke-width="1.2" /><strong>暂无保留的关键画面</strong>
              <p>
                可能尚未产生结果、保存已关闭、记录已清理，或检测发生在此功能启用前。右侧仅展示会话结果摘要。
              </p>
            </div>
            <template v-if="result">
              <div class="section-heading">
                <NTag :bordered="false" size="small">选中时刻的历史证据</NTag
                ><JudgmentSummary :value="result.judgment" historical />
              </div>
              <div class="counts" aria-label="历史类别数量">
                <span v-for="category in session.context.categories" :key="category.id"
                  >{{ category.description || category.name }}：{{
                    result.scene.counts[category.id] ?? 0
                  }}</span
                >
              </div>
              <details class="technical-details">
                <summary>选中时刻的场景明细</summary>
                <SceneResult :session="session" :result="result" historical />
              </details>
            </template>
          </section>
          <aside class="session-summary" role="region" aria-label="本次检测结果汇总">
            <h3>本次检测结果汇总</h3>
            <p class="section-note">整次检测的记录，与左侧选中时刻分开展示。</p>
            <SceneResult
              v-if="session.last_result.scene"
              :session="session"
              :result="session.last_result"
              historical
            />
            <p v-else class="empty-note">暂无会话结果摘要</p>
            <div class="end-summary">
              <span>结束原因</span>
              <p>
                {{ session.error || endReasons[session.end_reason ?? ''] || '未记录或尚未结束' }}
              </p>
            </div>
            <RouterLink
              v-if="session.replaced_by_session_id"
              :to="{
                path: '/detection-records',
                query: { session: session.replaced_by_session_id },
              }"
              >查看接替记录</RouterLink
            >
          </aside>
        </div>
        <details class="technical-details">
          <summary>配置与追溯信息</summary>
          <div class="metadata">
            <span
              >产品编号<strong>{{
                session.context.product_id ||
                session.context.external_trigger?.product_id ||
                '未填写'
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
        </details>
      </template>
    </div>
    <div class="dialog-footer">
      <NButton :disabled="expanded" @click="emit('close')">关闭</NButton>
    </div>
  </AppDialog>
  <EvidenceImageDialog
    v-if="expanded && result?.jpeg_base64 && session"
    :result="result"
    :categories="session.context.categories"
    @close="expanded = false"
  />
</template>
<style scoped>
:global(.app-dialog.wide:has(.record-detail)) {
  width: min(1840px, calc(100vw - 80px));
}
.record-detail {
  max-height: calc(100dvh - 185px);
  overflow-y: auto;
  padding: 0 24px 20px;
  display: grid;
  gap: 16px;
}
.detail-toolbar,
.record-heading,
.section-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
}
.detail-toolbar,
.section-heading > span,
.eyebrow {
  color: var(--muted);
  font-size: 12px;
}
.record-heading {
  padding: 4px 0;
}
h2 {
  margin: 4px 0 6px;
  font-size: 23px;
  font-weight: 600;
}
h3 {
  margin: 0;
  font-size: 14px;
  font-weight: 600;
}
.record-facts {
  display: grid;
  grid-template-columns: 1.3fr 1.3fr 0.7fr 0.7fr;
  padding: 14px 18px;
  background: var(--surface-soft);
  border-radius: 10px;
  gap: 20px;
}
.record-facts > span,
.metadata span {
  display: grid;
  gap: 6px;
  color: var(--muted);
  font-size: 12px;
  min-width: 0;
}
.record-facts strong,
.metadata strong {
  color: var(--text);
  font-weight: 500;
  overflow-wrap: anywhere;
}
.record-workspace {
  display: grid;
  grid-template-columns: 210px minmax(0, 1fr) clamp(260px, 22%, 340px);
  gap: 18px;
  align-items: start;
}
.timeline-panel,
.session-summary {
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 14px;
  display: grid;
  gap: 12px;
  min-width: 0;
}
.timeline {
  max-height: clamp(400px, calc(100dvh - 420px), 800px);
  overflow-y: auto;
  display: grid;
  gap: 8px;
}
.timeline button {
  text-align: left;
  border: 1px solid var(--border);
  background: var(--surface);
  border-radius: 8px;
  padding: 12px;
  display: grid;
  gap: 6px;
  cursor: pointer;
  color: var(--muted);
  font: inherit;
  font-size: 12px;
}
.timeline button.selected {
  border-color: var(--accent);
  background: var(--accent-soft);
}
.timeline strong {
  color: var(--text);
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
.evidence-content :deep(.detection-viewer) {
  height: clamp(320px, calc(100dvh - 620px), 720px);
  max-height: none;
  aspect-ratio: auto;
  cursor: zoom-in;
}
.session-summary {
  max-height: clamp(500px, calc(100dvh - 340px), 1000px);
  overflow-y: auto;
}
.counts {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  font-size: 12px;
}
.counts span {
  background: var(--surface-soft);
  border: 1px solid var(--border);
  padding: 6px 10px;
  border-radius: 6px;
}
.end-summary {
  border-top: 1px solid var(--border);
  padding-top: 12px;
  font-size: 12px;
  color: var(--muted);
}
p {
  font-size: 12px;
  color: var(--muted);
  line-height: 1.7;
  margin: 0;
  overflow-wrap: anywhere;
}
.empty-note {
  padding: 16px 0;
}
.empty-evidence {
  display: grid;
  justify-items: center;
  align-content: center;
  gap: 14px;
  min-height: 340px;
  background: var(--surface-soft);
  border: 1px dashed var(--border);
  border-radius: 10px;
  color: var(--muted);
  padding: 24px;
  text-align: center;
}
.technical-details {
  border-top: 1px solid var(--border);
  padding-top: 10px;
}
.technical-details summary {
  cursor: pointer;
  color: var(--text-secondary);
  font-size: 12px;
  padding: 8px 0;
}
.metadata {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 16px;
  padding-top: 12px;
}
.metadata .wide {
  grid-column: span 2;
}
</style>
