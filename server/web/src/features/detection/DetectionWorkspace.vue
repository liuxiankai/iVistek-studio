<script setup lang="ts">
import { computed, onUnmounted, ref, toRaw, watch } from 'vue'
import { RouterLink } from 'vue-router'
import { NAlert, NButton, NInput, NSelect, NPopconfirm, NTag, useMessage } from 'naive-ui'
import { Plus, Play, Square, Settings2, Trash2, ScanLine, RefreshCw } from '@lucide/vue'
import PagePagination from '../../components/PagePagination.vue'
import { message, request } from '../../lib/http'
import type { Page } from '../projects/api'
import ApplicationForm from './ApplicationForm.vue'
import type { EvidencePage } from './records/api'
import RoutePreview from './RoutePreview.vue'
import DetectionViewer from './DetectionViewer.vue'
import LiveVideo from '../stations/LiveVideo.vue'
import SceneResult from './plugins/SceneResult.vue'
import JudgmentSummary from './JudgmentSummary.vue'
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
  pageSize = ref(20),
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
  sessionPageSize = ref(20),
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
const historicalFrame = ref<DetectionResult | null>(null)
const historyError = ref('')
let evidenceController: AbortController | undefined
const imageInspection = computed(
  () => (session.value?.context.task ?? plan.value?.task) === 'image',
)
const showVideo = computed(() => displayMode.value === 'video' && !imageInspection.value)
const displayedFrame = computed(() => (viewingLive.value ? result.value : historicalFrame.value))
async function loadCompletedFrame() {
  evidenceController?.abort()
  historicalFrame.value = null
  historyError.value = ''
  const currentSession = session.value
  if (
    !currentSession ||
    currentSession.state !== 'completed' ||
    currentSession.context.task !== 'image'
  )
    return
  const current = (evidenceController = new AbortController())
  try {
    const events = await request<EvidencePage>(`/detection/records/${currentSession.id}/evidence`, {
      signal: current.signal,
    })
    const event = events.items.find(
      (item) => item.sequence === currentSession.last_result.sequence && item.has_image,
    )
    if (!event || current.signal.aborted) return
    const evidence = await request<{ result: DetectionResult }>(
      `/detection/records/${currentSession.id}/evidence/${event.id}`,
      { signal: current.signal },
    )
    if (current.signal.aborted || session.value?.id !== currentSession.id) return
    const value = evidence.result
    if (
      value.session_id !== currentSession.id ||
      value.sequence !== currentSession.last_result.sequence ||
      value.station_revision !== currentSession.station_revision ||
      value.source_id !== currentSession.source_id ||
      value.app_revision !== currentSession.app_revision
    )
      throw new Error('保存画面与当前会话不匹配。')
    historicalFrame.value = value
  } catch (cause) {
    if (!current.signal.aborted) historyError.value = message(cause)
  }
}
const running = ref<Session>()
const sessionFresh = ref(false)
const viewingLive = computed(() => !!session.value && activeStates.has(session.value.state))
const categories = computed(() => session.value?.context.categories ?? plan.value?.categories ?? [])
const sceneResult = computed(() =>
  viewingLive.value ? result.value : (session.value?.last_result ?? null),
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
    const response = await request<Page<Application>>(
      `/detection/apps?page=${page.value}&page_size=${pageSize.value}`,
      {
        signal: current.signal,
      },
    )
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
      `/detection/apps/${selected.value}/sessions?page=${sessionPage.value}&page_size=${sessionPageSize.value}`,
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
      `/detection/sessions/${sessionId.value}/latest?image=${!showVideo.value}`,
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
  evidenceController?.abort()
  historicalFrame.value = null
  historyError.value = ''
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
watch([page, pageSize], () => void load(), { immediate: true })
watch(selected, () => {
  sessionFresh.value = false
  running.value = undefined
  sessions.value = []
  sessionId.value = ''
  sessionPage.value = 1
  sessionTotal.value = 0
  void loadSessions()
})
watch([sessionPage, sessionPageSize], () => void loadSessions())
watch([sessionId, viewingLive, displayMode], resetFrames)
watch(
  () => `${session.value?.id}:${session.value?.state}:${session.value?.last_result.sequence}`,
  () => void loadCompletedFrame(),
)
onUnmounted(() => {
  disposed = true
  generation++
  listController?.abort()
  sessionController?.abort()
  frameController?.abort()
  evidenceController?.abort()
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
      <p>配置工位图像来源与检测方案，查看检测画面和判定结果。</p>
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
    <p>先配置工位图像来源，再创建检测应用；模型检测场景还需选择已训练的模型。</p>
    <NButton type="primary" @click="creating = true">创建第一个应用</NButton>
  </div>

  <div v-else-if="apps.length" class="detection-layout">
    <section v-if="application" class="application-detail">
      <section class="control-panel" aria-label="检测操作">
        <div class="application-heading">
          <div>
            <div class="application-picker">
              <label>当前应用</label>
              <NSelect
                v-model:value="selected"
                filterable
                :disabled="busy || loading"
                :options="apps.map((item) => ({ label: item.name, value: item.id }))"
                aria-label="切换检测应用"
              />
              <PagePagination
                v-if="total"
                :page="page"
                :page-size="pageSize"
                :total="total"
                :busy="busy || loading"
                @change="page = $event"
                @size-change="
                  ($event) => {
                    pageSize = $event
                    page = 1
                  }
                "
              />
            </div>
            <p>
              {{ application.config.station_name }} · {{ application.config.plans.length }} 条方案 ·
              v{{ application.revision }}
            </p>
            <p v-if="application.config.external_code">
              上位机指令码：{{ application.config.external_code }}
            </p>
          </div>
          <div class="heading-actions">
            <NButton :disabled="busy" @click="previewing = true">验证方案匹配</NButton>
            <NButton :disabled="busy || !!running" @click="edit"
              ><Settings2 :size="15" />配置</NButton
            ><NPopconfirm @positive-click="remove"
              ><template #trigger
                ><NButton :disabled="busy || !!running" aria-label="删除应用"
                  ><Trash2 :size="16" /></NButton></template
              >删除此检测应用？模型、工位视频源和历史会话仍保留。</NPopconfirm
            >
          </div>
        </div>

        <div class="run-controls">
          <div class="plan-selection">
            <div class="plan-selection-field">
              <label>检测方案</label>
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
            </div>
            <div class="plan-selection-field">
              <label>产品编号 <span>手动检测可选</span></label>
              <NInput
                v-model:value="productId"
                :disabled="busy || !!running"
                :maxlength="100"
                placeholder="产品编号（手动检测可选）"
                :input-props="{ 'aria-label': '检测产品编号' }"
              />
            </div>
          </div>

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
        </div>
        <p v-if="plan && !running" class="detection-note">
          待启动：<template v-if="plan.model_id"
            >{{ plan.project_name }} · {{ plan.model_name }} · </template
          >{{ plan.source_name }} ·
          {{ plan.plugin_name }}
          <span v-if="Object.keys(plan.match).length">
            ·
            {{
              Object.entries(plan.match)
                .map(([key, value]) => `${key}=${value}`)
                .join('，')
            }}</span
          >
        </p>
      </section>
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

      <div class="monitor-layout">
        <section class="monitor-panel" aria-label="检测画面与性能">
          <div class="monitor-heading">
            <h3>检测画面</h3>
            <div v-if="viewingLive && !imageInspection" class="display-switch">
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
            </div>
          </div>
          <div
            class="monitor-stage"
            :class="{ 'is-historical': session && !viewingLive && !imageInspection }"
          >
            <LiveVideo
              v-if="viewingLive && sessionFresh && session && showVideo"
              :key="session.id"
              :active="viewingLive"
              :url="`/api/stations/${encodeURIComponent(session.station_id)}/sources/${session.source_id}/preview/video`"
              label="检测应用实时视频"
            />
            <DetectionViewer
              v-else-if="viewingLive || !sceneResult?.scene || imageInspection"
              :result="displayedFrame"
              :categories="categories"
              :active="viewingLive"
              :historical="!!session && !viewingLive"
              :error="liveError || historyError"
              :interactive="imageInspection"
            />

            <div v-else class="historical-placeholder">
              <ScanLine :size="32" :stroke-width="1.3" />
              <strong>当前为历史会话</strong>
              <span>关键画面与检测过程请查看详细记录</span>
              <RouterLink
                v-if="session"
                :to="{ path: '/detection-records', query: { session: session.id } }"
                >查看关键画面</RouterLink
              >
            </div>
          </div>
          <p v-if="viewingLive" class="display-note">
            {{ showVideo ? '视频连续播放，检测结果独立更新' : '检查结果对应当前采集画面' }}
          </p>
          <p v-if="imageInspection && !viewingLive" class="display-note">
            检测完成后保留本次画面；可滚轮放大、拖动画面查看异常位置。
          </p>
          <NAlert v-if="historyError" type="warning" :show-icon="false"
            >{{ historyError }}<NButton @click="loadCompletedFrame">重新读取画面</NButton></NAlert
          >
          <div class="detection-stats">
            <span v-if="!imageInspection">{{
              result ? `本帧 ${result.detections.length} 个目标` : '暂无实时结果'
            }}</span
            ><span v-else>{{
              viewingLive
                ? '正在检查图像'
                : session?.state === 'completed'
                  ? '检测已完成'
                  : '等待检测'
            }}</span
            ><span title="包含图片解码、预处理、模型计算和结果整理，不含传输与页面显示时间"
              >单帧处理
              {{ displayedFrame ? `${displayedFrame.elapsed_ms.toFixed(0)} ms` : '—' }}</span
            ><span v-if="result?.model_ms && result.model_ms > 0"
              >模型计算 {{ result.model_ms.toFixed(0) }} ms</span
            ><span>已处理 {{ session?.processed ?? 0 }} 帧</span
            ><span v-if="result">帧号 {{ result.sequence }}</span>
          </div>

          <div class="application-context">
            <div>
              <span>{{
                imageInspection ? '检测方式' : session ? '所选会话模型' : '待启动模型'
              }}</span
              ><strong>{{
                imageInspection
                  ? '图像检查'
                  : (session?.context.model_name ?? plan?.model_name ?? '请选择方案')
              }}</strong>
            </div>
            <div>
              <span>执行工位</span><strong>{{ application.config.station_name }}</strong>
            </div>
            <div>
              <span>图像来源</span
              ><strong>{{
                session?.context.source_name ?? plan?.source_name ?? '请选择方案'
              }}</strong>
            </div>
          </div>
        </section>
        <section class="result-panel" aria-label="检测结果面板">
          <div class="result-heading">
            <h3>检测流程SOP</h3>
            <NTag size="small" :bordered="false" :type="viewingLive ? 'info' : 'default'">{{
              session ? (viewingLive ? '当前会话' : '历史会话') : '等待启动'
            }}</NTag>
          </div>
          <p v-if="session" class="detection-note">
            所选会话：{{ session.context.plan_name ?? '原单方案' }} · 产品
            {{
              session.context.product_id || session.context.external_trigger?.product_id || '未填写'
            }}
          </p>

          <div class="result-content">
            <JudgmentSummary
              v-if="session"
              :value="viewingLive ? result?.judgment : session.judgment"
              :historical="!viewingLive"
              :state="session.state"
              :error="session.error"
              compact-verdict
              :result-message="sceneResult?.scene?.message"
            />

            <SceneResult
              v-if="session"
              :session="session"
              :result="sceneResult"
              :historical="!viewingLive"
            />

            <div v-if="!session" class="result-empty">
              <ScanLine :size="28" :stroke-width="1.3" /><strong>等待检测结果</strong
              ><span>选择方案并启动检测后，这里会显示识别目标与场景判定。</span>
            </div>
          </div>
        </section>
      </div>
      <section class="session-history">
        <div class="history-heading">
          <h3>最近检测记录</h3>
          <span>切换会话查看结果与判定</span>
        </div>
        <p v-if="session?.context.external_trigger" class="history-note">
          {{ session.context.external_trigger.origin === 'diagnostic' ? '现场联调' : '上位机触发' }}
          · 产品：{{ session.context.external_trigger.product_id }} · 指令码：{{
            session.context.external_trigger.code
          }}<br />
          现场请求编号：{{ session.context.external_trigger.request_id }}
        </p>
        <p v-if="!sessions.length">尚未启动检测。</p>
        <div v-else class="session-list" aria-label="最近检测会话">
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
        </div>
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
          本次检测已被新请求接替，检测结论请以上方最终判定为准。接替会话：{{
            session.replaced_by_session_id
          }}。
        </p>
        <PagePagination
          v-if="sessionTotal"
          :page="sessionPage"
          :page-size="sessionPageSize"
          :total="sessionTotal"
          @change="sessionPage = $event"
          @size-change="
            ($event) => {
              sessionPageSize = $event
              sessionPage = 1
            }
          "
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
.detection-layout,
.application-detail {
  display: grid;
  gap: 16px;
  min-width: 0;
}
.application-picker {
  display: flex;
  align-items: center;
  gap: 12px;
}
.application-picker label {
  font-size: 12px;
  color: var(--muted);
  flex-shrink: 0;
}
.application-picker > .n-select {
  width: 320px;
  font-weight: 600;
}
.application-picker :deep(.pagination) {
  margin: 0;
  gap: 10px;
}
.control-panel,
.monitor-panel,
.result-panel,
.session-history {
  min-width: 0;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  box-shadow: var(--shadow-panel);
}
.control-panel {
  padding: 18px 20px;
  display: grid;
  gap: 14px;
}
.application-heading,
.heading-actions,
.detection-toolbar,
.detection-toolbar > div,
.monitor-heading,
.result-heading,
.history-heading {
  display: flex;
  align-items: center;
  gap: 10px;
}
.application-heading,
.monitor-heading,
.result-heading,
.history-heading {
  justify-content: space-between;
}
.application-heading {
  gap: 16px;
  flex-wrap: wrap;
}
.application-heading > div:first-child {
  min-width: 0;
}
h2 {
  margin: 0;
  font-size: 19px;
}
.application-heading p {
  display: inline-block;
  margin: 4px 16px 0 0;
  font-size: 12px;
  color: var(--muted);
}
.run-controls {
  display: flex;
  align-items: end;
  gap: 24px;
  padding-top: 14px;
  border-top: 1px solid var(--border);
}
.plan-selection {
  display: grid;
  grid-template-columns: minmax(180px, 1.2fr) minmax(180px, 1fr);
  gap: 14px;
  flex: 1;
  min-width: 0;
}
.plan-selection-field {
  display: grid;
  gap: 6px;
  min-width: 0;
}
.plan-selection-field label {
  color: var(--text-secondary);
  font-size: 12px;
}
.plan-selection-field label span {
  color: var(--subtle);
  font-size: 11px;
  margin-left: 6px;
}
.detection-toolbar {
  gap: 18px;
  flex-shrink: 0;
}
.detection-toolbar > div {
  align-items: start;
  flex-direction: column;
  gap: 5px;
}
.detection-toolbar > div > span:last-child {
  color: var(--muted);
  font-size: 11px;
}
.monitor-layout {
  display: grid;
  grid-template-columns: minmax(0, 1fr) clamp(340px, 32%, 520px);
  align-items: start;
  gap: 16px;
}
.monitor-panel {
  overflow: hidden;
}
.monitor-heading,
.result-heading {
  min-height: 62px;
  padding: 12px 18px;
}
h3 {
  font-size: 14px;
  margin: 0;
}
.display-switch > div {
  display: flex;
  gap: 6px;
}
.monitor-stage {
  margin: 0 14px;
  aspect-ratio: 16 / 9;
  max-height: var(--preview-max-height);
  display: flex;
  align-items: center;
  justify-content: center;
  overflow: hidden;
  background: var(--media-bg);
  border-radius: 10px;
}
.monitor-stage :deep(.detection-viewer),
.monitor-stage :deep(.preview-screen) {
  height: 100%;
  max-height: none;
  border-radius: 0;
}
.monitor-stage.is-historical {
  aspect-ratio: auto;
  min-height: 260px;
}
.monitor-stage.is-historical :deep(.detection-viewer) {
  aspect-ratio: auto;
  min-height: 260px;
}
.historical-placeholder,
.result-empty {
  display: grid;
  justify-items: center;
  align-content: center;
  gap: 12px;
  padding: 24px;
  text-align: center;
  font-size: 12px;
  line-height: 1.8;
}
.historical-placeholder {
  color: var(--media-muted);
}
.historical-placeholder strong {
  color: var(--media-text);
  font-size: 15px;
}
.historical-placeholder a {
  color: var(--media-text);
  text-decoration: underline;
  text-underline-offset: 4px;
}
.display-note {
  color: var(--muted);
  font-size: 11px;
  margin: 10px 18px 0;
}
.detection-stats {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 20px;
  padding: 14px 18px;
  color: var(--text-secondary);
  font-size: 12px;
  font-variant-numeric: tabular-nums;
}
.application-context {
  display: grid;
  grid-template-columns: 1.2fr 1fr 1fr;
  gap: 16px;
  border-top: 1px solid var(--border);
  background: var(--surface-soft);
  padding: 14px 18px;
}
.application-context span,
.application-context strong {
  display: block;
}
.application-context span {
  font-size: 11px;
  color: var(--muted);
  margin-bottom: 5px;
}
.application-context strong {
  font-size: 12px;
  font-weight: 500;
  overflow-wrap: anywhere;
}
.result-heading {
  border-bottom: 1px solid var(--border);
}
.result-panel > .detection-note {
  padding: 12px 16px;
  font-size: 11px;
}
.result-content {
  display: grid;
  gap: 14px;
  max-height: clamp(600px, calc(100dvh - 550px), 1000px);
  overflow: auto;
  scrollbar-width: thin;
  padding: 0 16px 16px;
}
.result-empty {
  min-height: 240px;
  color: var(--muted);
}
.result-empty strong {
  color: var(--text-secondary);
}
.detection-note,
.history-note {
  margin: 0;
  color: var(--muted);
  font-size: 12px;
  line-height: 1.7;
  overflow-wrap: anywhere;
}
.session-history {
  padding: 18px 20px;
}
.history-heading {
  margin-bottom: 14px;
}
.history-heading > span,
.session-history > p {
  color: var(--muted);
  font-size: 12px;
}
.session-list {
  max-height: 240px;
  overflow-y: auto;
  scrollbar-width: thin;
  padding: 3px;
}
.session-list > button {
  display: grid;
  grid-template-columns: 1fr 1.4fr 1fr;
  align-items: center;
  gap: 16px;
  width: 100%;
  padding: 12px;
  background: var(--surface);
  border: 1px solid transparent;
  border-bottom-color: var(--border);
  color: var(--text-secondary);
  font-size: 12px;
  cursor: pointer;
  margin-bottom: 4px;
  border-radius: 8px;
  text-align: left;
}
.session-list > button > span:last-child {
  text-align: right;
}
.session-list > button:hover {
  background: var(--surface-soft);
}
.session-list > button.selected {
  border-color: var(--accent-border);
  background: var(--accent-soft);
  color: var(--accent);
}
.session-history > a {
  display: inline-flex;
  color: var(--accent);
  font-size: 12px;
  font-weight: 500;
  padding: 10px 0 0;
}
</style>
