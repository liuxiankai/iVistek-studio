<script setup lang="ts">
import { computed, onUnmounted, ref, toRaw, watch } from 'vue'
import { RouterLink } from 'vue-router'
import { NAlert, NButton, NInput, NSelect, NPopconfirm, NTag, useMessage } from 'naive-ui'
import { Plus, Play, Square, Settings2, Trash2, ScanLine, RefreshCw } from '@lucide/vue'
import PagePagination from '../../components/PagePagination.vue'
import { message, request } from '../../lib/http'
import type { Page } from '../projects/api'
import ApplicationForm from './ApplicationForm.vue'
import RoutePreview from './RoutePreview.vue'
import DetectionViewer from './DetectionViewer.vue'
import LiveVideo from '../stations/LiveVideo.vue'
import SceneResult from './plugins/SceneResult.vue'
import JudgmentSummary from './JudgmentSummary.vue'
import { sceneUIRegistry } from './plugins/registry'
import {
  activeStates,
  stateLabels,
  sessionLabel,
  type Application,
  type DetectionResult,
  type Session,
} from './api'

const toast = useMessage()
const apps = ref<Application[]>([]),
  page = ref(1),
  total = ref(0),
  selected = ref(''),
  loading = ref(false),
  busy = ref(false),
  error = ref('')
const creating = ref(false),
  editing = ref<Application>(),
  sessions = ref<Session[]>([]),
  sessionId = ref(''),
  sessionPage = ref(1),
  sessionTotal = ref(0)
const result = ref<DetectionResult | null>(null),
  liveError = ref('')
const application = computed(() => apps.value.find((item) => item.id === selected.value))
const selectedPlan = ref(''),
  productId = ref('')
const previewing = ref(false)
function preferredDisplay(): 'video' | 'result' {
  try {
    return sessionStorage.getItem('detection.display') === 'result' ? 'result' : 'video'
  } catch {
    return 'video'
  }
}
const displayMode = ref<'video' | 'result'>(preferredDisplay())
watch(displayMode, (mode) => {
  try {
    sessionStorage.setItem('detection.display', mode)
  } catch {
    /* Browser storage can be disabled. */
  }
})
const plan = computed(() =>
  application.value?.config.plans.find((item) => item.id === selectedPlan.value),
)
watch(application, (value) => {
  if (!value?.config.plans.some((item) => item.id === selectedPlan.value))
    selectedPlan.value = value?.config.plans[0]?.id ?? ''
})
const session = computed(() => sessions.value.find((item) => item.id === sessionId.value))
const running = ref<Session>()
const sessionFresh = ref(false)
const viewingLive = computed(() => !!session.value && activeStates.has(session.value.state))
const categories = computed(() => session.value?.context.categories ?? plan.value?.categories ?? [])
const sceneResult = computed(() =>
  viewingLive.value ? result.value : (session.value?.last_result ?? null),
)
const sceneNote = computed(
  () =>
    sceneUIRegistry.get(session.value?.context.plugin_id ?? plan.value?.plugin_id ?? '')?.note ??
    '',
)
let listController: AbortController | undefined,
  sessionController: AbortController | undefined,
  frameController: AbortController | undefined
let sessionTimer: ReturnType<typeof setTimeout> | undefined,
  frameTimer: ReturnType<typeof setTimeout> | undefined,
  expiryTimer: ReturnType<typeof setTimeout> | undefined
let lastSequence = -1,
  frameDeadline = 0
let disposed = false,
  generation = 0,
  startKey = '',
  startSignature = ''
async function load() {
  listController?.abort()
  const current = new AbortController()
  listController = current
  loading.value = true
  error.value = ''
  try {
    const response = await request<Page<Application>>(`/detection/apps?page=${page.value}`, {
      signal: current.signal,
    })
    if (current.signal.aborted) return
    apps.value = response.items
    total.value = response.total
    if (!apps.value.some((item) => item.id === selected.value))
      selected.value = apps.value[0]?.id ?? ''
  } catch (cause) {
    if (!current.signal.aborted) error.value = message(cause)
  } finally {
    if (!current.signal.aborted) loading.value = false
  }
}
async function loadSessions() {
  clearTimeout(sessionTimer)
  sessionController?.abort()
  if (!selected.value) return
  const current = new AbortController()
  sessionController = current
  try {
    const response = await request<Page<Session>>(
      `/detection/apps/${selected.value}/sessions?page=${sessionPage.value}`,
      { signal: current.signal, timeoutMs: 5000 },
    )
    if (current.signal.aborted) return
    const newest =
      sessionPage.value === 1
        ? response
        : await request<Page<Session>>(`/detection/apps/${selected.value}/sessions?page=1`, {
            signal: current.signal,
            timeoutMs: 5000,
          })
    if (current.signal.aborted) return
    const wasFollowingLive = viewingLive.value && sessionPage.value === 1
    sessionFresh.value = true
    running.value = newest.items.find((item) => activeStates.has(item.state))
    sessions.value = response.items
    sessionTotal.value = response.total
    if (wasFollowingLive && session.value?.end_reason === 'replaced' && running.value)
      sessionId.value = running.value.id
    else if (!sessions.value.some((item) => item.id === sessionId.value))
      sessionId.value = sessions.value[0]?.id ?? ''
  } catch (cause) {
    if (!current.signal.aborted) {
      sessionFresh.value = false
      liveError.value = message(cause)
      result.value = null
    }
  } finally {
    if (!disposed && !current.signal.aborted)
      sessionTimer = setTimeout(() => void loadSessions(), 1500)
  }
}
function clearFrame() {
  clearTimeout(expiryTimer)
  result.value = null
}
function resetFrames() {
  generation++
  frameController?.abort()
  clearTimeout(frameTimer)
  clearFrame()
  lastSequence = -1
  frameDeadline = 0
  liveError.value = ''
  if (viewingLive.value && !document.hidden) void loadFrame(generation)
}
async function followCurrent() {
  if (sessionPage.value !== 1) sessionPage.value = 1
  else await loadSessions()
  if (running.value) sessionId.value = running.value.id
}
async function loadFrame(run: number) {
  if (run !== generation || !viewingLive.value || document.hidden) return
  const current = new AbortController()
  frameController = current
  const requestedAt = performance.now()
  try {
    const value = await request<DetectionResult | null>(
      `/detection/sessions/${sessionId.value}/latest?image=${displayMode.value === 'result'}`,
      { signal: current.signal, timeoutMs: 4000, cache: 'no-store' },
    )
    if (run !== generation || current.signal.aborted) return
    if (
      value &&
      (value.session_id !== sessionId.value ||
        value.station_id !== session.value?.station_id ||
        value.source_id !== session.value?.source_id ||
        value.app_revision !== session.value?.app_revision ||
        value.station_revision !== session.value?.station_revision)
    )
      throw new Error('结果版本与当前会话不匹配，已停止显示。')
    if (value) {
      const lifetime = value.image_remaining_ms
      if (
        !Number.isSafeInteger(value.sequence) ||
        value.sequence < 0 ||
        value.sequence < lastSequence ||
        typeof lifetime !== 'number' ||
        !Number.isInteger(lifetime) ||
        lifetime < 0 ||
        lifetime > 8000
      )
        throw new Error('检测结果的帧号或有效期无效，已停止显示。')
      // Subtract the whole request duration conservatively. A repeated frame
      // must never extend its original deadline, including after a timeout.
      const deadline = requestedAt + lifetime
      frameDeadline = value.sequence === lastSequence ? Math.min(frameDeadline, deadline) : deadline
      lastSequence = value.sequence
      clearFrame()
      const remaining = frameDeadline - performance.now()
      if (remaining <= 0) liveError.value = '实时结果已过期，等待新的检测画面。'
      else {
        result.value = value
        liveError.value = ''
        expiryTimer = setTimeout(() => {
          if (run !== generation || result.value?.sequence !== value.sequence) return
          clearFrame()
          liveError.value = '实时结果已过期，等待新的检测画面。'
        }, remaining)
      }
    } else {
      clearFrame()
      liveError.value = ''
    }
  } catch (cause) {
    if (run === generation && !current.signal.aborted) {
      clearFrame()
      liveError.value = message(cause)
    }
  }
  if (run === generation && !disposed) {
    const fps = Math.max(1, Math.min(30, session.value?.context.capture_fps ?? 5))
    const delay = Math.max(0, 1000 / fps - (performance.now() - requestedAt))
    frameTimer = setTimeout(() => void loadFrame(run), liveError.value ? 1000 : delay)
  }
}
function edit() {
  if (application.value) editing.value = structuredClone(toRaw(application.value))
}
function closeForm() {
  creating.value = false
  editing.value = undefined
}
function saved(value: Application) {
  creating.value = false
  editing.value = undefined
  selected.value = value.id
  toast.success('检测应用已保存')
  if (page.value !== 1 && !apps.value.some((item) => item.id === value.id)) page.value = 1
  void load()
}
async function start() {
  if (!application.value || !plan.value || busy.value) return
  busy.value = true
  error.value = ''
  const id = application.value.id,
    revision = application.value.revision
  const selection = { plan_id: plan.value.id, product_id: productId.value.trim() }
  const signature = JSON.stringify({ id, revision, ...selection })
  if (signature !== startSignature) {
    startSignature = signature
    startKey = crypto.randomUUID()
  }
  try {
    const value = await request<Session>(`/detection/apps/${id}/sessions`, {
      method: 'POST',
      body: JSON.stringify({ request_id: startKey, revision, ...selection }),
    })
    startSignature = ''
    startKey = ''
    sessionPage.value = 1
    sessionId.value = value.id
    await loadSessions()
  } catch (cause) {
    error.value = message(cause)
  } finally {
    busy.value = false
  }
}
async function stop() {
  if (!running.value || busy.value) return
  busy.value = true
  error.value = ''
  try {
    const stopped = await request<Session>(`/detection/sessions/${running.value.id}/stop`, {
      method: 'POST',
    })
    sessionController?.abort()
    sessions.value = sessions.value.map((item) => (item.id === stopped.id ? stopped : item))
    running.value = undefined
    generation++
    frameController?.abort()
    clearTimeout(frameTimer)
    clearFrame()
    await loadSessions()
  } catch (cause) {
    error.value = message(cause)
  } finally {
    busy.value = false
  }
}
async function remove() {
  if (!application.value || busy.value) return
  busy.value = true
  error.value = ''
  try {
    await request(`/detection/apps/${application.value.id}`, {
      method: 'DELETE',
      body: JSON.stringify({ revision: application.value.revision }),
    })
    toast.success('检测应用已删除')
    await load()
  } catch (cause) {
    error.value = message(cause)
  } finally {
    busy.value = false
  }
}
function visibility() {
  resetFrames()
}
document.addEventListener('visibilitychange', visibility)
watch(page, () => void load(), { immediate: true })
watch(selected, () => {
  sessionFresh.value = false
  running.value = undefined
  sessions.value = []
  sessionId.value = ''
  sessionPage.value = 1
  sessionTotal.value = 0
  void loadSessions()
})
watch(sessionPage, () => void loadSessions())
watch([sessionId, viewingLive, displayMode], resetFrames)
onUnmounted(() => {
  disposed = true
  generation++
  listController?.abort()
  sessionController?.abort()
  frameController?.abort()
  clearTimeout(sessionTimer)
  clearTimeout(frameTimer)
  clearTimeout(expiryTimer)
  document.removeEventListener('visibilitychange', visibility)
})
</script>
<template>
  <header class="page-header">
    <div>
      <h1>检测应用</h1>
      <p>将训练模型连接到工位视频，查看识别结果与场景判定。</p>
    </div>
    <div class="heading-actions">
      <NButton :disabled="busy" @click="load"><RefreshCw :size="16" />刷新</NButton
      ><NButton type="primary" :disabled="busy" @click="creating = true"
        ><Plus :size="16" />创建应用</NButton
      >
    </div>
  </header>
  <NAlert v-if="error" type="error" :show-icon="false" class="feedback" role="alert">{{
    error
  }}</NAlert>
  <div v-if="loading && !apps.length" class="loading-state">正在加载检测应用…</div>
  <div v-else-if="!apps.length && !error" class="empty-state">
    <ScanLine :size="40" :stroke-width="1.3" />
    <h2>从模型到现场检测</h2>
    <p>先完成模型训练和工位视频配置，再创建检测应用。</p>
    <NButton type="primary" @click="creating = true">创建第一个应用</NButton>
  </div>
  <div v-else-if="apps.length" class="detection-layout">
    <aside class="application-list">
      <div class="list-caption">
        检测应用 <span>{{ total }}</span>
      </div>
      <button
        v-for="item in apps"
        :key="item.id"
        :class="{ selected: item.id === selected }"
        :disabled="busy"
        @click="selected = item.id"
      >
        <ScanLine :size="18" />
        <div>
          <strong>{{ item.name }}</strong
          ><small>{{ item.config.project_name }}</small>
        </div></button
      ><PagePagination
        :page="page"
        :page-size="20"
        :total="total"
        :busy="busy || loading"
        @change="page = $event"
      />
    </aside>
    <section v-if="application" class="application-detail">
      <div class="application-heading">
        <div>
          <h2>{{ application.name }}</h2>
          <p>
            {{ application.config.plans.length }} 条检测方案 · 应用版本 {{ application.revision }}
          </p>
          <p v-if="application.config.external_code">
            上位机指令码：{{ application.config.external_code }}
          </p>
        </div>
        <div class="heading-actions">
          <NButton :disabled="busy" @click="previewing = true">验证方案匹配</NButton>
          <NButton :disabled="busy || !!running" @click="edit"><Settings2 :size="15" />配置</NButton
          ><NPopconfirm @positive-click="remove"
            ><template #trigger
              ><NButton :disabled="busy || !!running" aria-label="删除应用"
                ><Trash2 :size="16" /></NButton></template
            >删除此检测应用？模型、工位视频源和历史会话仍保留。</NPopconfirm
          >
        </div>
      </div>
      <div class="application-context">
        <div>
          <span>当前会话 / 待启动模型</span
          ><strong>{{ session?.context.model_name ?? plan?.model_name ?? '请选择方案' }}</strong>
        </div>
        <div>
          <span>执行工位</span><strong>{{ application.config.station_name }}</strong>
        </div>
        <div>
          <span>视频源</span><strong>{{ application.config.source_name }}</strong>
        </div>
      </div>
      <div class="plan-selection">
        <NSelect
          v-model:value="selectedPlan"
          :disabled="busy || !!running"
          :options="
            application.config.plans.map((item) => ({
              label: `${item.name} · ${item.inspection_item}`,
              value: item.id,
            }))
          "
          aria-label="启动方案"
        />
        <NInput
          v-model:value="productId"
          :disabled="busy || !!running"
          :maxlength="100"
          placeholder="产品编号（手动检测可选）"
          :input-props="{ 'aria-label': '检测产品编号' }"
        />
      </div>
      <p v-if="plan" class="detection-note">
        待启动：{{ plan.name }} · {{ plan.model_name }} · {{ plan.plugin_name }}
        <span v-if="Object.keys(plan.match).length">
          ·
          {{
            Object.entries(plan.match)
              .map(([key, value]) => `${key}=${value}`)
              .join('，')
          }}</span
        >
      </p>
      <p v-if="session" class="detection-note">
        所选会话：{{ session.context.plan_name ?? '原单方案' }} · 产品
        {{ session.context.product_id || session.context.external_trigger?.product_id || '未填写' }}
      </p>
      <div class="detection-toolbar">
        <div>
          <NTag :type="running ? 'info' : 'default'" :bordered="false">{{
            running ? stateLabels[running.state] : '未运行'
          }}</NTag
          ><span
            >最长 {{ application.config.duration_seconds }} 秒 · 采样
            {{ application.config.capture_fps }} 帧/秒</span
          >
        </div>
        <NButton v-if="running" :loading="busy" :disabled="busy" @click="stop"
          ><Square :size="15" />停止检测</NButton
        ><NButton v-else type="primary" :loading="busy" :disabled="busy" @click="start"
          ><Play :size="16" />启动检测</NButton
        >
      </div>
      <NAlert v-if="running && running.id !== sessionId" type="info" :show-icon="false">
        正在查看历史会话，当前检测仍在运行。
        <NButton size="small" @click="followCurrent">查看当前检测</NButton>
      </NAlert>
      <NAlert
        v-if="session?.error || liveError"
        :type="session?.state === 'failed' || liveError ? 'error' : 'info'"
        :show-icon="false"
        >{{ liveError || session?.error }}</NAlert
      >
      <JudgmentSummary
        v-if="session"
        :value="viewingLive ? result?.judgment : session.judgment"
        :historical="!viewingLive"
      />
      <SceneResult
        v-if="session"
        :session="session"
        :result="sceneResult"
        :historical="!viewingLive"
      />
      <div v-if="viewingLive" class="detection-toolbar">
        <div>
          <NButton
            :type="displayMode === 'video' ? 'primary' : 'default'"
            @click="displayMode = 'video'"
            >实时视频</NButton
          >
          <NButton
            :type="displayMode === 'result' ? 'primary' : 'default'"
            @click="displayMode = 'result'"
            >检测结果帧</NButton
          >
        </div>
        <span>{{
          displayMode === 'video'
            ? '视频连续播放，检测结果独立更新'
            : '检测框与该次推理图片对应，更新速度受检测采样和推理耗时影响'
        }}</span>
      </div>
      <LiveVideo
        v-if="viewingLive && sessionFresh && session && displayMode === 'video'"
        :key="session.id"
        :active="viewingLive"
        :url="`/api/stations/${encodeURIComponent(session.station_id)}/sources/${session.source_id}/preview/video`"
        label="检测应用实时视频"
      />
      <DetectionViewer
        v-else-if="viewingLive || !sceneResult?.scene"
        :result="result"
        :categories="categories"
        :active="viewingLive"
        :error="liveError"
      />
      <div class="detection-stats">
        <span>{{ result ? `本帧 ${result.detections.length} 个目标` : '暂无实时结果' }}</span
        ><span title="包含图片解码、预处理、模型计算和结果整理，不含传输与页面显示时间"
          >单帧处理 {{ result ? `${result.elapsed_ms.toFixed(0)} ms` : '—' }}</span
        ><span v-if="result?.model_ms && result.model_ms > 0"
          >模型计算 {{ result.model_ms.toFixed(0) }} ms</span
        ><span>已处理 {{ session?.processed ?? 0 }} 帧</span
        ><span v-if="result">帧号 {{ result.sequence }}</span>
      </div>
      <div v-if="result" class="category-counts">
        <span v-for="category in categories" :key="category.id"
          ><i :style="{ background: category.color }" />{{ category.description || category.name }}
          <strong>{{ result.scene.counts[category.id] ?? 0 }}</strong></span
        >
      </div>
      <p class="detection-note">
        {{ result?.scene.message || sceneNote }}
        关闭页面不会停止检测，到时自动结束；需要提前结束请点击停止检测。
      </p>
      <section class="session-history">
        <h3>检测记录</h3>
        <p v-if="session?.context.external_trigger" class="history-note">
          {{ session.context.external_trigger.origin === 'diagnostic' ? '现场联调' : '上位机触发' }}
          · 产品：{{ session.context.external_trigger.product_id }} · 指令码：{{
            session.context.external_trigger.code
          }}<br />
          现场请求编号：{{ session.context.external_trigger.request_id }}
        </p>
        <p v-if="!sessions.length">尚未启动检测。</p>
        <button
          v-for="item in sessions"
          :key="item.id"
          :class="{ selected: item.id === sessionId }"
          @click="sessionId = item.id"
        >
          <span>{{ new Date(item.created_at).toLocaleString() }}</span
          ><span
            >应用 v{{ item.app_revision }} · {{ item.context.plan_name ?? '原单方案' }} ·
            {{ sessionLabel(item) }}</span
          ><span
            >{{
              item.context.product_id || item.context.external_trigger?.product_id || '页面启动'
            }}
            · {{ item.processed }} 帧</span
          >
        </button>
        <p v-if="session && !viewingLive" class="history-note">
          当前选择历史会话，此处展示末帧摘要；关键画面与中间变化请查看详细记录，不保存完整录像。{{
            session.last_result.scene?.message
          }}
        </p>
        <RouterLink
          v-if="session"
          :to="{ path: '/detection-records', query: { session: session.id } }"
          >查看详细记录与关键画面</RouterLink
        >
        <p v-if="session?.replaced_by_session_id" class="history-note">
          本次检测已被新请求接替，未作为合格完成。接替会话：{{ session.replaced_by_session_id }}。
        </p>
        <PagePagination
          v-if="sessionTotal > 20"
          :page="sessionPage"
          :page-size="20"
          :total="sessionTotal"
          @change="sessionPage = $event"
        />
      </section>
    </section>
  </div>
  <RoutePreview
    v-if="previewing && application"
    :application="application"
    @close="previewing = false"
  />
  <ApplicationForm
    v-if="creating || editing"
    :application="editing"
    @close="closeForm"
    @saved="saved"
  />
</template>
<style scoped>
.plan-selection {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px;
}
.heading-actions,
.detection-toolbar,
.detection-toolbar > div {
  display: flex;
  align-items: center;
  gap: 10px;
}
.detection-layout {
  display: grid;
  grid-template-columns: 240px minmax(0, 1fr);
  gap: 24px;
  align-items: start;
}
.application-list {
  background: white;
  border: 1px solid #e1e7ef;
  border-radius: 9px;
  padding: 10px;
}
.list-caption {
  display: flex;
  justify-content: space-between;
  padding: 8px 8px 16px;
  color: #7b8798;
  font-size: 12px;
}
.application-list > button {
  display: flex;
  align-items: center;
  gap: 10px;
  text-align: left;
  width: 100%;
  padding: 13px 10px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  cursor: pointer;
  color: #56657b;
}
.application-list > button.selected {
  background: #edf4ff;
  color: #2563eb;
}
.application-list strong,
.application-list small {
  display: block;
  overflow-wrap: anywhere;
}
.application-list strong {
  font-weight: 500;
}
.application-list small {
  margin-top: 4px;
  font-size: 11px;
  color: #7b8798;
}
.application-detail {
  display: grid;
  gap: 16px;
}
.application-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
}
h2 {
  margin: 0;
  font-size: 20px;
}
.application-heading p {
  margin: 5px 0 0;
  color: #7b8798;
  font-size: 12px;
}
.application-context {
  display: grid;
  grid-template-columns: 1fr 1fr 1fr;
  gap: 14px;
  background: white;
  border: 1px solid #e1e7ef;
  border-radius: 8px;
  padding: 15px 18px;
}
.application-context span,
.application-context strong {
  display: block;
}
.application-context span {
  font-size: 11px;
  color: #7b8798;
  margin-bottom: 7px;
}
.application-context strong {
  font-size: 13px;
  font-weight: 500;
  overflow-wrap: anywhere;
}
.detection-toolbar {
  justify-content: space-between;
}
.detection-toolbar span,
.detection-stats,
.detection-note,
.history-note {
  color: #7b8798;
  font-size: 12px;
}
.detection-stats {
  display: flex;
  gap: 22px;
}
.category-counts {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
}
.category-counts > span {
  border: 1px solid #e1e7ef;
  background: white;
  border-radius: 5px;
  padding: 6px 10px;
  font-size: 12px;
  display: flex;
  align-items: center;
  gap: 9px;
}
.category-counts i {
  width: 6px;
  height: 6px;
  border-radius: 2px;
}
.detection-note {
  margin: 0;
  line-height: 1.7;
}
.session-history {
  border-top: 1px solid #e1e7ef;
  padding-top: 12px;
}
.session-history h3 {
  font-size: 14px;
  margin: 0 0 12px;
}
.session-history > button {
  display: flex;
  width: 100%;
  justify-content: space-between;
  gap: 16px;
  padding: 10px 12px;
  background: white;
  border: 1px solid #e1e7ef;
  color: #607087;
  font-size: 12px;
  cursor: pointer;
  margin-bottom: 6px;
  border-radius: 5px;
}
.session-history > button.selected {
  border-color: #9dbdef;
  background: #f5f9ff;
}
</style>
