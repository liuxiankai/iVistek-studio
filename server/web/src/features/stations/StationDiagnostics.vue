<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import { NAlert, NButton, NFormItem, NInput, NSelect, NTag, NSwitch } from 'naive-ui'
import { Activity, ArrowRight, Copy, Play, Radio, Search, Square } from '@lucide/vue'
import AppDialog from '../../components/AppDialog.vue'
import AttributeFields from '../detection/AttributeFields.vue'
import JudgmentSummary from '../detection/JudgmentSummary.vue'
import LiveDiagnosticPanel from './LiveDiagnosticPanel.vue'
import { message, request } from '../../lib/http'
import { stateLabels as detectionLabels, activeStates } from '../detection/api'
import { stateLabels } from './api'
import type { DiagnosticJob, DiagnosticSnapshot, FieldCommand, LiveDiagnostic } from './diagnostics'

const props = defineProps<{ stationId: string; stationName: string }>()
const emit = defineEmits<{ close: [] }>()
const snapshot = ref<DiagnosticSnapshot>(),
  error = ref(''),
  loadError = ref(''),
  busy = ref(false)
const code = ref(''),
  product = ref(''),
  requestId = ref(''),
  selected = ref('')
const transport = ref<'controller' | 'twin'>('controller')
const includeImage = ref(false)
const connectionId = ref(''),
  connectionBusy = ref(false),
  selectedPlan = ref('')
let renewAt = 0,
  renewEnabled = false
const persistent = computed(() => (snapshot.value?.diagnostic_protocol ?? 0) >= 2)
const ownsConnection = computed(
  () =>
    !!connectionId.value &&
    snapshot.value?.live?.connection_id?.replaceAll('-', '') ===
      connectionId.value.replaceAll('-', ''),
)
const connected = computed(
  () =>
    ownsConnection.value &&
    snapshot.value?.live?.state === 'connected' &&
    snapshot.value.live.fresh,
)
const plans = computed(
  () => snapshot.value?.applications.find((app) => app.external_code === code.value)?.plans ?? [],
)
const selectedPlanValue = computed(() => plans.value.find((plan) => plan.id === selectedPlan.value))
function choosePlan(value: string) {
  selectedPlan.value = value
  const plan = plans.value.find((item) => item.id === value)
  if (plan) {
    inspectionItem.value = plan.inspection_item
    attributes.value = { ...plan.match }
    attributesKey.value++
  }
}
watch(code, () => choosePlan(plans.value[0]?.id ?? ''))
async function connection(action: 'connect' | 'renew' | 'disconnect') {
  if (action === 'connect' && !connectionId.value) connectionId.value = crypto.randomUUID()
  if (!connectionId.value) return
  const value = await request<LiveDiagnostic>(`${endpoint}/connection`, {
    method: 'POST',
    body: JSON.stringify({ action, connection_id: connectionId.value, transport: transport.value }),
    signal: controller.signal,
    timeoutMs: 5000,
  })
  if (snapshot.value) snapshot.value.live = value
  renewEnabled = action !== 'disconnect'
  renewAt = Date.now() + 5000
  if (action === 'disconnect') connectionId.value = ''
}
async function changeConnection(action: 'connect' | 'disconnect') {
  connectionBusy.value = true
  error.value = ''
  try {
    await connection(action)
  } catch (cause) {
    error.value = message(cause)
    renewEnabled = false
  } finally {
    connectionBusy.value = false
  }
}
const inspectionItem = ref(''),
  attributes = ref<Record<string, string>>({}),
  attributesValid = ref(true),
  attributesKey = ref(0)
const awaiting = ref<DiagnosticJob>()
const pending = computed(
  () =>
    awaiting.value?.state === 'pending' ||
    snapshot.value?.jobs.some((job) => job.state === 'pending'),
)
const ready = computed(
  () =>
    snapshot.value?.online &&
    [1, 2].includes(snapshot.value.diagnostic_protocol) &&
    (!persistent.value || connected.value) &&
    !connectionBusy.value &&
    !!snapshot.value.metrics &&
    !pending.value &&
    !busy.value &&
    !loadError.value,
)
const jobs = computed(() => {
  const items = snapshot.value?.jobs ?? []
  return awaiting.value && !items.some((job) => job.id === awaiting.value?.id)
    ? [awaiting.value, ...items]
    : items
})
const chosen = computed(() => jobs.value.find((job) => job.id === selected.value))
const metrics = computed(() => (!loadError.value ? snapshot.value?.metrics : null))
const detection = computed(() => snapshot.value?.detection)
const result = computed(() =>
  !loadError.value && snapshot.value?.online ? detection.value?.result : null,
)
const capture = computed(() =>
  snapshot.value?.captures.find((item) => item.session_id === detection.value?.id),
)
const queryValid = computed(() =>
  /^[0-9a-f]{32}$|^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(requestId.value.trim()),
)
const endpoint = `/stations/${encodeURIComponent(props.stationId)}/diagnostics`
const controller = new AbortController()
let timer: ReturnType<typeof setTimeout> | undefined
let signature = '',
  operationId = ''
const labels: Record<FieldCommand['type'], string> = {
  start: '启动检测',
  status: '查询结果',
  subscribe: '验证订阅',
  stop: '停止检测',
}
const storageKey = `ivistek-commission:${props.stationId}`
try {
  const saved: unknown = JSON.parse(sessionStorage.getItem(storageKey) ?? 'null')
  if (
    saved &&
    typeof saved === 'object' &&
    'requestId' in saved &&
    typeof saved.requestId === 'string'
  )
    requestId.value = saved.requestId
} catch {
  /* Storage may be unavailable; server history remains available. */
}
async function load() {
  clearTimeout(timer)
  try {
    const value = await request<DiagnosticSnapshot>(endpoint, {
      signal: controller.signal,
      timeoutMs: 5000,
      cache: 'no-store',
    })
    if (controller.signal.aborted) return
    snapshot.value = value
    if (!code.value) code.value = value.applications[0]?.external_code ?? ''
    if (!requestId.value && value.jobs[0]) requestId.value = value.jobs[0].command.request_id
    const finished = value.jobs.find((job) => job.id === awaiting.value?.id)
    if (finished) awaiting.value = finished
    if (!selected.value) selected.value = value.jobs[0]?.id ?? ''
    loadError.value = ''
    if (renewEnabled && Date.now() >= renewAt) {
      try {
        await connection('renew')
      } catch (cause) {
        error.value = message(cause)
        renewEnabled = false
        if (snapshot.value?.live) snapshot.value.live.fresh = false
      }
    }
  } catch (cause) {
    if (!controller.signal.aborted) loadError.value = message(cause)
  } finally {
    if (!controller.signal.aborted) timer = setTimeout(() => void load(), 1500)
  }
}
function newProduct() {
  requestId.value = crypto.randomUUID()
  product.value = ''
  signature = ''
}
async function send(type: FieldCommand['type']) {
  if (
    !ready.value ||
    !queryValid.value ||
    (type === 'start' && (!product.value.trim() || !code.value || !attributesValid.value))
  )
    return
  busy.value = true
  error.value = ''
  const command: FieldCommand = { version: 1, type, request_id: requestId.value.trim() }
  if (transport.value === 'twin' && includeImage.value) command.include_image = true
  if (type === 'start')
    Object.assign(command, {
      code: code.value,
      product_id: product.value.trim(),
      inspection_item: inspectionItem.value.trim(),
      attributes: attributes.value,
    })
  const payload = { transport: transport.value, command }
  const serialized = JSON.stringify(payload)
  if (signature !== serialized) {
    signature = serialized
    operationId = crypto.randomUUID()
  }
  try {
    sessionStorage.setItem(storageKey, JSON.stringify({ requestId: requestId.value }))
  } catch {
    /* History also persists on the server. */
  }
  try {
    const job = await request<DiagnosticJob>(endpoint, {
      method: 'POST',
      body: JSON.stringify({
        ...payload,
        request_id: operationId,
        ...(persistent.value ? { connection_id: connectionId.value } : {}),
      }),
      signal: controller.signal,
    })
    awaiting.value = job
    selected.value = job.id
    signature = ''
    await load()
  } catch (cause) {
    if (!controller.signal.aborted) error.value = message(cause)
  } finally {
    busy.value = false
  }
}
function inspect(job: DiagnosticJob) {
  selected.value = job.id
  requestId.value = job.command.request_id
  if (job.command.type === 'start') {
    code.value = job.command.code ?? ''
    product.value = job.command.product_id ?? ''
    inspectionItem.value = job.command.inspection_item ?? ''
    attributes.value = { ...job.command.attributes }
    attributesKey.value++
  }
}
async function copy() {
  try {
    await navigator.clipboard.writeText(requestId.value)
  } catch {
    error.value = '复制失败，请手动复制请求编号。'
  }
}
function time(value: number) {
  return value ? new Date(value * 1000).toLocaleTimeString() : '暂无记录'
}
void load()
onUnmounted(() => {
  if (connectionId.value)
    void request(`${endpoint}/connection`, {
      method: 'POST',
      keepalive: true,
      timeoutMs: 3000,
      body: JSON.stringify({
        action: 'disconnect',
        connection_id: connectionId.value,
        transport: transport.value,
      }),
    }).catch(() => {
      /* A lost disconnect is also covered by the connection lease. */
    })
  controller.abort()
  clearTimeout(timer)
})
</script>

<template>
  <AppDialog title="现场联调与诊断" wide :busy="busy" @close="emit('close')">
    <div class="dialog-body diagnostic-body">
      <div class="diagnostic-heading">
        <div>
          <strong>{{ stationName }}</strong>
          <p>模拟现场指令，检查连接、采集与检测结果。</p>
        </div>
        <NTag :type="!loadError && snapshot?.online ? 'success' : 'default'" :bordered="false">{{
          loadError ? '状态读取失败' : snapshot?.online ? '工位在线' : '工位未连接'
        }}</NTag>
      </div>
      <NAlert v-if="loadError || error" type="error" :show-icon="false" role="alert">{{
        error || loadError
      }}</NAlert>
      <NAlert v-if="snapshot && snapshot.diagnostic_protocol < 2" type="warning" :show-icon="false"
        >请更新并重启工位端以启用持续联调；旧版本只支持单次回执。</NAlert
      >
      <NAlert
        v-if="
          persistent &&
          !ownsConnection &&
          snapshot?.live?.connection_id &&
          ['connecting', 'connected'].includes(snapshot.live.state)
        "
        type="info"
        :show-icon="false"
      >
        此工位已有其他窗口的模拟连接，当前仅查看记录。请在原窗口断开后再建立连接。
      </NAlert>
      <div class="diagnostic-grid">
        <div class="diagnostic-card">
          <Radio :size="17" /><span>上位机连接</span
          ><strong>{{ metrics ? `${metrics.controller_clients} 个` : '状态未知' }}</strong
          ><small>{{ metrics ? '已通过现场凭据认证' : '请检查工位与通信配置' }}</small>
        </div>
        <div class="diagnostic-card">
          <Radio :size="17" /><span>数字孪生连接</span
          ><strong>{{ metrics ? `${metrics.twin_clients} 个` : '状态未知' }}</strong
          ><small>连接不代表已订阅结果</small>
        </div>
        <div class="diagnostic-card">
          <Activity :size="17" /><span>视频采集</span
          ><strong>{{
            !loadError && snapshot?.online
              ? capture
                ? (stateLabels[capture.state] ?? capture.state)
                : '未采集'
              : '状态未知'
          }}</strong
          ><small>{{ capture?.error || '仅检测或预览时采集' }}</small>
        </div>
        <div class="diagnostic-card">
          <Activity :size="17" /><span>最近单帧处理</span
          ><strong>{{ result ? `${result.elapsed_ms.toFixed(0)} ms` : '暂无有效结果' }}</strong
          ><small>{{ result ? `有效帧 ${result.sequence}` : '过期结果不作为实时结果显示' }}</small>
        </div>
      </div>
      <NAlert
        v-if="snapshot?.communication.error || snapshot?.communication.config_error"
        type="warning"
        :show-icon="false"
        >{{ snapshot.communication.error || snapshot.communication.config_error }}</NAlert
      >
      <p v-if="snapshot" class="diagnostic-note">
        通信配置 v{{ snapshot.communication.revision }} / 工位已应用 v{{
          snapshot.communication.applied_revision
        }}
        ·
        {{
          loadError || !snapshot.online
            ? '通信状态未知'
            : snapshot.communication.state === 'listening'
              ? '端口已监听'
              : snapshot.communication.state === 'disabled'
                ? '现场通信未启用，请先配置现场通信'
                : '等待工位通信就绪'
        }}
        · 最近心跳 {{ time(snapshot.last_seen) }}
      </p>
      <div class="diagnostic-workspace" :class="{ persistent }">
        <section class="diagnostic-command">
          <div class="diagnostic-section">
            <h3>模拟上位机 / 数字孪生</h3>
            <NButton size="small" :disabled="busy || pending" @click="newProduct"
              >新建检测请求</NButton
            >
          </div>
          <NAlert type="info" :show-icon="false"
            >工位通过真实现场端口持续连接。发送启动会执行真实检测；断开连接不会停止检测。外部设备网络仍需实机联调。</NAlert
          >
          <div class="diagnostic-form">
            <NFormItem label="通信通道"
              ><NSelect
                v-model:value="transport"
                :disabled="busy || pending || connectionBusy || ownsConnection"
                :options="[
                  { label: '上位机 TCP', value: 'controller' },
                  { label: '数字孪生 WebSocket（只读）', value: 'twin' },
                ]"
                aria-label="通信通道"
            /></NFormItem>
            <NFormItem label="检测应用"
              ><NSelect
                v-model:value="code"
                :disabled="busy || pending || transport === 'twin'"
                :options="
                  snapshot?.applications.map((app) => ({
                    label: `${app.name} · ${app.external_code}`,
                    value: app.external_code,
                  })) ?? []
                "
                placeholder="先给检测应用配置指令码"
                aria-label="检测指令码"
            /></NFormItem>
            <NFormItem label="产品编号"
              ><NInput
                v-model:value="product"
                :disabled="busy || pending || transport === 'twin'"
                :maxlength="100"
                placeholder="例如 TEST-001"
                :input-props="{ 'aria-label': '联调产品编号' }"
            /></NFormItem>
            <NFormItem label="检测请求编号"
              ><div class="request-field">
                <NInput
                  v-model:value="requestId"
                  :disabled="busy || pending"
                  placeholder="点击新建，或粘贴原请求 UUID"
                  :input-props="{ 'aria-label': '检测请求编号' }"
                /><NButton :disabled="!requestId" aria-label="复制请求编号" @click="copy"
                  ><Copy :size="15"
                /></NButton></div
            ></NFormItem>
          </div>
          <div v-if="persistent" class="connection-bar">
            <NTag :type="connected && !loadError ? 'success' : 'default'" :bordered="false">{{
              loadError
                ? '连接状态未知'
                : snapshot?.live?.state === 'connecting'
                  ? '正在连接'
                  : connected
                    ? '模拟连接已建立'
                    : snapshot?.live?.state === 'error'
                      ? '连接失败'
                      : '模拟连接未建立'
            }}</NTag>
            <NButton
              v-if="!ownsConnection"
              :disabled="!snapshot?.online || !!loadError || connectionBusy"
              @click="changeConnection('connect')"
              >建立联调连接</NButton
            >
            <NButton v-else :disabled="connectionBusy" @click="changeConnection('disconnect')"
              >断开联调连接</NButton
            >
            <span v-if="snapshot?.live?.error">{{ snapshot.live.error }}</span>
          </div>
          <NFormItem v-if="transport === 'controller' && plans.length" label="检测方案">
            <NSelect
              :value="selectedPlan"
              :disabled="busy || pending"
              :options="
                plans.map((plan) => ({
                  label: `${plan.name} · 检测项 ${plan.inspection_item}`,
                  value: plan.id,
                }))
              "
              aria-label="联调检测方案"
              @update:value="choosePlan"
            />
          </NFormItem>
          <p v-if="selectedPlanValue && transport === 'controller'" class="section-note">
            模型：{{ selectedPlanValue.model_name }} · 视频源：{{ selectedPlanValue.source_name }}
          </p>
          <details v-if="transport === 'controller'" class="manual-routing">
            <summary>消息匹配字段（已按方案填充，可手动修改测试）</summary>
            <NFormItem v-if="transport === 'controller'" label="检测项编号">
              <NInput
                v-model:value="inspectionItem"
                :disabled="busy || pending"
                :maxlength="60"
                placeholder="与检测方案中的编号一致，单方案可留空"
                :input-props="{ 'aria-label': '联调检测项编号' }"
              />
            </NFormItem>
            <NFormItem v-if="transport === 'controller'" label="业务属性">
              <AttributeFields
                :key="attributesKey"
                v-model="attributes"
                :disabled="busy || pending"
                @valid="attributesValid = $event"
              />
            </NFormItem>
          </details>
          <p v-if="transport === 'controller'" class="section-note">
            新请求通过校验后会接替此工位正在运行的检测，包括页面启动的检测。重试沿用原请求编号；停止只影响该编号对应的会话。
          </p>
          <div class="diagnostic-actions">
            <label v-if="transport === 'twin'" class="image-option">
              <NSwitch
                v-model:value="includeImage"
                :disabled="busy || pending"
                aria-label="验证画面接收"
              /><span>验证画面接收</span>
            </label>
            <NButton
              v-if="transport === 'controller'"
              type="primary"
              :disabled="!ready || !queryValid || !product.trim() || !code || !attributesValid"
              @click="send('start')"
              ><Play :size="15" />发送启动</NButton
            >
            <NButton :disabled="!ready || !queryValid" @click="send('status')"
              ><Search :size="15" />查询原请求</NButton
            >
            <NButton :disabled="!ready || !queryValid" @click="send('subscribe')"
              ><Radio :size="15" />{{ persistent ? '订阅结果' : '验证订阅' }}</NButton
            >
            <NButton
              v-if="transport === 'controller'"
              :disabled="!ready || !queryValid"
              @click="send('stop')"
              ><Square :size="15" />停止原请求</NButton
            >
            <span v-if="pending">正在等待工位回执…</span>
          </div>
          <p class="diagnostic-note">
            重试启动请保留原请求编号。启动后自动订阅；订阅绑定当前请求，不会自动跟随其他产品。关闭弹窗会断开测试连接，检测继续。
          </p>
        </section>
        <LiveDiagnosticPanel
          v-if="persistent"
          :live="snapshot?.live"
          :available="!!snapshot?.online && !loadError && ownsConnection"
        />
      </div>
      <details class="platform-observation">
        <summary>工位运行概况（平台观察，与本连接回执分开）</summary>
        <div v-if="detection" class="diagnostic-runtime">
          <div>
            <strong>最近检测会话</strong
            ><NTag size="small" :bordered="false">{{
              detectionLabels[detection.state] ?? detection.state
            }}</NTag>
          </div>
          <p>
            {{ detection.model_name }} · {{ detection.plugin_name }} · 已处理
            {{ detection.processed }} 帧
          </p>
          <p v-if="detection.product_id">
            产品 {{ detection.product_id }} · 请求 {{ detection.request_id }}
          </p>
          <p v-if="detection.plan_name">
            方案 {{ detection.plan_name }} · 检测项 {{ detection.inspection_item }}
          </p>
          <NAlert
            v-if="detection.error"
            :type="detection.state === 'failed' ? 'error' : 'info'"
            :show-icon="false"
            >{{ detection.error }}</NAlert
          >
          <p v-else>
            {{
              result?.scene.message ||
              detection.final_scene?.message ||
              (activeStates.has(detection.state)
                ? '等待新的有效观测；可检查视频采集状态。'
                : '当前会话已结束，可在检测应用中查看记录。')
            }}
          </p>
          <JudgmentSummary :value="detection.judgment" />
          <div v-if="result" class="diagnostic-counts">
            <span v-for="category in detection.categories" :key="category.id"
              >{{ category.description || category.name }}
              <strong>{{ result.scene.counts[category.id] ?? 0 }}</strong></span
            >
          </div>
        </div>
      </details>
      <div v-if="metrics" class="diagnostic-telemetry">
        <span
          >最近指令 {{ metrics.last_command || '无' }} · {{ time(metrics.last_command_at) }}</span
        ><span
          >指令往返 {{ metrics.last_elapsed_ms.toFixed(0) }} ms · 回复码
          {{ metrics.last_reply_code || '—' }}</span
        ><span>最近结果发送 {{ time(metrics.last_delivery_at) }}</span>
      </div>
      <div class="diagnostic-section">
        <h3>联调记录</h3>
        <span>最近 20 条 · 回执为当时快照</span>
      </div>
      <p v-if="!jobs.length" class="diagnostic-note">尚无联调记录。新建请求后可发送第一条指令。</p>
      <div class="diagnostic-history">
        <button
          v-for="job in jobs"
          :key="job.id"
          :class="{ selected: selected === job.id }"
          :disabled="busy || pending"
          @click="inspect(job)"
        >
          <span
            >{{ time(job.created_at) }} · {{ labels[job.command.type] }} ·
            {{ job.transport === 'controller' ? 'TCP' : 'WebSocket' }}</span
          ><strong>{{
            job.state === 'pending' ? '等待回执' : job.state === 'succeeded' ? '收到回执' : '未完成'
          }}</strong
          ><ArrowRight :size="14" />
        </button>
      </div>
      <div v-if="chosen" class="diagnostic-reply">
        <strong
          >指令回执
          <span v-if="chosen.elapsed_ms">· {{ chosen.elapsed_ms.toFixed(0) }} ms</span></strong
        >
        <p>请求 {{ chosen.command.request_id }}</p>
        <p>
          {{
            chosen.error ||
            chosen.reply.message ||
            (chosen.state === 'pending'
              ? '等待工位执行。'
              : chosen.reply.state
                ? (detectionLabels[chosen.reply.state] ?? chosen.reply.state)
                : '尚无结果')
          }}
        </p>
        <p v-if="chosen.reply.type === 'snapshot'">
          {{ chosen.reply.valid ? '回执包含有效检测结果' : '本次回执暂无有效检测结果'
          }}{{ chosen.reply.product_id ? ` · 产品 ${chosen.reply.product_id}` : '' }}
          {{ chosen.reply.end_reason === 'replaced' ? ' · 已被新检测接替' : '' }}
        </p>
        <p v-if="chosen.reply.image_requested">
          {{
            chosen.reply.image_receipt?.received
              ? `已通过工位 WebSocket 接收并解码画面：帧 ${chosen.reply.image_receipt.sequence}，${chosen.reply.image_receipt.bytes} 字节。`
              : '本次未收到有效实时画面，请确认原请求正在检测且有新鲜结果。'
          }}
          回执只保留接收摘要，不保留画面。
        </p>
        <details v-if="chosen.reply.type">
          <summary>查看协议回复</summary>
          <pre>{{ JSON.stringify(chosen.reply, null, 2) }}</pre>
        </details>
      </div>
    </div>
    <footer class="dialog-footer">
      <NButton :disabled="busy" @click="emit('close')">关闭</NButton>
    </footer>
  </AppDialog>
</template>

<style scoped>
:global(.app-dialog.wide:has(.diagnostic-body)) {
  width: min(1600px, calc(100vw - 80px));
}
.diagnostic-workspace.persistent {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
  gap: 20px;
  align-items: start;
}
.diagnostic-command {
  display: grid;
  gap: 12px;
  min-width: 0;
}
.diagnostic-command :deep(.n-form-item-feedback-wrapper) {
  display: none;
}
.connection-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  font-size: 12px;
}
.manual-routing summary,
.platform-observation summary {
  cursor: pointer;
  font-size: 12px;
  color: var(--text-secondary);
  padding: 8px 0;
}
.diagnostic-command .diagnostic-actions {
  flex-wrap: wrap;
}
.diagnostic-body {
  display: grid;
  gap: 14px;
  max-height: calc(100vh - 210px);
  overflow-y: auto;
}
.diagnostic-heading,
.diagnostic-section,
.diagnostic-runtime > div,
.diagnostic-actions {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.diagnostic-heading p,
.diagnostic-note,
.diagnostic-telemetry,
.diagnostic-section > span {
  color: var(--muted);
  font-size: 12px;
  margin: 4px 0;
  line-height: 1.7;
}
.diagnostic-grid {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 12px;
}
.diagnostic-card {
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 13px;
  display: grid;
  grid-template-columns: 20px 1fr auto;
  align-items: center;
  gap: 7px;
  color: var(--text-secondary);
}
.diagnostic-card strong {
  color: var(--text);
  font-size: 17px;
}
.diagnostic-card small {
  grid-column: 2 / -1;
  color: var(--muted);
  font-size: 11px;
}
.diagnostic-runtime,
.diagnostic-reply {
  background: var(--surface-soft);
  border-radius: 8px;
  padding: 14px 18px;
  font-size: 12px;
  overflow-wrap: anywhere;
}
.diagnostic-runtime p,
.diagnostic-reply p {
  margin: 7px 0;
}
.diagnostic-section h3 {
  margin: 0;
  font-size: 14px;
}
.diagnostic-form {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 0 18px;
}
.request-field {
  display: flex;
  gap: 6px;
  width: 100%;
}
.diagnostic-actions {
  justify-content: start;
}
.image-option {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  color: var(--text-secondary);
  font-size: 12px;
}
.diagnostic-actions > span {
  color: var(--muted);
  font-size: 12px;
}
.diagnostic-telemetry {
  display: flex;
  flex-wrap: wrap;
  gap: 14px;
}
.diagnostic-history {
  max-height: 150px;
  overflow: auto;
  display: grid;
  gap: 5px;
}
.diagnostic-history button {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 9px 12px;
  border: 1px solid var(--border);
  background: var(--surface);
  color: var(--text-secondary);
  border-radius: 6px;
  text-align: left;
  cursor: pointer;
}
.diagnostic-history button.selected {
  background: var(--accent-soft);
  border-color: var(--accent-border);
}
.diagnostic-history button span {
  flex: 1;
}
.diagnostic-reply pre {
  max-height: 200px;
  overflow: auto;
  white-space: pre-wrap;
}
.diagnostic-reply summary {
  cursor: pointer;
  color: var(--accent);
}
.diagnostic-counts {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.diagnostic-counts span {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 5px;
  padding: 4px 8px;
}
</style>
