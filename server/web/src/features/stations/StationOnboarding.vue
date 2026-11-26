<script setup lang="ts">
import { onMounted, onUnmounted, ref, watch } from 'vue'
import { NAlert, NButton, NInput, NRadioButton, NRadioGroup } from 'naive-ui'
import { Copy, RefreshCw } from '@lucide/vue'
import AppDialog from '../../components/AppDialog.vue'
import { HttpError, message, request } from '../../lib/http'
import type { Station } from './api'

const emit = defineEmits<{ close: []; configure: [station: Station] }>()
interface Connection {
  platform_id: string
  platform_address: string
  local_only: boolean
  tls: boolean
  token_env: string
}
const connection = ref<Connection>(),
  mode = ref('local'),
  stationId = ref('')
const error = ref(''),
  status = ref(''),
  checking = ref(false),
  found = ref<Station>()
const copied = ref(false)
const pairingCode = ref(''),
  pairingBusy = ref(false),
  pairingCopied = ref(false)
let pairingExpiry: ReturnType<typeof setTimeout> | undefined
async function generatePairing() {
  pairingBusy.value = true
  error.value = ''
  pairingCode.value = ''
  pairingCopied.value = false
  clearTimeout(pairingExpiry)
  try {
    const result = await request<{ code: string; expires_in: number }>(
      '/stations/connection/pairing',
      {
        method: 'POST',
        body: JSON.stringify({}),
        signal: metadataController.signal,
      },
    )
    pairingCode.value = result.code
    pairingExpiry = setTimeout(() => {
      pairingCode.value = ''
    }, result.expires_in * 1000)
  } catch (cause) {
    if (!metadataController.signal.aborted) error.value = message(cause)
  } finally {
    pairingBusy.value = false
  }
}
async function copyPairing() {
  try {
    await navigator.clipboard.writeText(pairingCode.value)
    pairingCopied.value = true
  } catch {
    error.value = '无法自动复制，请选中配对码手动复制。'
  }
}
let controller: AbortController | undefined
const metadataController = new AbortController()

async function load() {
  error.value = ''
  try {
    connection.value = await request<Connection>('/stations/connection/setup', {
      signal: metadataController.signal,
      timeoutMs: 5000,
    })
  } catch (cause) {
    if (!metadataController.signal.aborted) error.value = message(cause)
  }
}
async function copy() {
  if (!connection.value) return
  try {
    await navigator.clipboard.writeText(
      `平台编号：${connection.value.platform_id}\n平台连接地址：${connection.value.platform_address}`,
    )
    copied.value = true
  } catch {
    error.value = '无法自动复制，请选中连接信息手动复制。'
  }
}
async function check() {
  controller?.abort()
  const current = new AbortController()
  controller = current
  found.value = undefined
  status.value = ''
  checking.value = true
  try {
    const result = await request<Station>(
      `/stations/${encodeURIComponent(stationId.value.trim())}`,
      { signal: current.signal, timeoutMs: 5000 },
    )
    if (current.signal.aborted) return
    found.value = result
    status.value = result.online
      ? `工位 ${result.name} 已在线，可以配置视频源。`
      : '该工位已注册，目前离线。请检查工位启动窗口中的连接状态。'
  } catch (cause) {
    if (!current.signal.aborted)
      status.value =
        cause instanceof HttpError && cause.status === 404
          ? '尚未收到此工位注册。请先在工位电脑上启动，并确认两端的连接地址、凭据和工位编号。'
          : message(cause)
  } finally {
    if (!current.signal.aborted) checking.value = false
  }
}
function configure() {
  if (found.value?.online) emit('configure', found.value)
}
watch(stationId, () => {
  controller?.abort()
  checking.value = false
  found.value = undefined
  status.value = ''
})
onMounted(load)
onUnmounted(() => {
  controller?.abort()
  metadataController.abort()
  clearTimeout(pairingExpiry)
})
</script>

<template>
  <AppDialog title="接入工位" wide @close="emit('close')">
    <div class="onboarding-body">
      <p class="intro">先让工位电脑连接平台，再配置视频源。工位端启动成功后会自动注册。</p>
      <NRadioGroup v-model:value="mode" aria-label="工位位置">
        <NRadioButton value="local">与服务端在同一台电脑</NRadioButton>
        <NRadioButton value="remote">另一台工位电脑</NRadioButton>
      </NRadioGroup>
      <NAlert v-if="error" type="error" :show-icon="false" role="alert"
        >{{ error }} <NButton text @click="load">重新读取</NButton></NAlert
      >
      <section>
        <h3><span>1</span>{{ mode === 'local' ? '启动本机工位' : '在工位电脑打开接入设置' }}</h3>
        <p>
          在工位电脑解压完整工位包，双击
          <code>iVistek-station.exe</code>。首次启动会自动打开连接设置页。
        </p>
        <p v-if="mode === 'local'">
          先启动服务端，再在工位设置页选择“连接本机平台”，点击“连接并启动”，无需手动复制凭据。
        </p>
        <p v-else>
          选择“使用配对码”，填写下方的平台连接地址及配对码。跨电脑连接还需部署人员配置证书。
        </p>
        <details>
          <summary>源码开发环境</summary>
          <p>
            Windows 可使用 <code>deploy/setup-station.cmd</code>；Linux 使用
            <code>bash deploy/setup-station.sh</code>。源码设置脚本仍采用管理员提供的接入凭据，正式
            EXE 使用下方的配对流程。
          </p>
        </details>
      </section>
      <section>
        <h3><span>2</span>填写连接信息并启动</h3>
        <div v-if="connection" class="connection-card">
          <dl>
            <dt>平台编号</dt>
            <dd>{{ connection.platform_id }}</dd>
            <dt>平台连接地址</dt>
            <dd>{{ connection.platform_address }}</dd>
          </dl>
          <NButton size="small" @click="copy"
            ><Copy :size="14" />{{ copied ? '已复制' : '复制连接信息' }}</NButton
          >
        </div>
        <NAlert v-if="mode === 'remote' && connection?.local_only" type="warning" :show-icon="false"
          >当前平台仅监听本机，其他电脑暂时无法接入。需先由部署人员配置可达监听地址、双方证书及允许的工位身份。</NAlert
        >
        <p>
          配对成功后自动保存连接信息，下次直接启动工位即可。同机自动连接不可用时，也可以使用配对码。
        </p>
        <div class="pairing-card">
          <NButton :loading="pairingBusy" :disabled="!connection" @click="generatePairing">{{
            pairingCode ? '重新生成配对码' : '生成配对码'
          }}</NButton>
          <template v-if="pairingCode">
            <code class="pairing-code">{{ pairingCode }}</code>
            <NButton size="small" @click="copyPairing">{{
              pairingCopied ? '已复制' : '复制配对码'
            }}</NButton>
          </template>
          <p>配对码 5 分钟内有效，仅可使用一次；重新生成后旧码立即失效。请仅交给需要接入的工位。</p>
        </div>
        <p v-if="mode === 'remote'">
          跨电脑必须启用证书连接。工位证书身份须等于工位编号，并由服务端允许；视频文件路径及证书路径均指工位电脑上的文件。
        </p>
      </section>
      <section>
        <h3><span>3</span>确认注册并配置视频源</h3>
        <label class="station-label" for="onboarding-station"
          >要检查的工位编号（工位连接页中显示）</label
        >
        <div class="check-row">
          <NInput
            v-model:value="stationId"
            :input-props="{ id: 'onboarding-station', 'aria-label': '要检查的工位编号' }"
            :maxlength="80"
          /><NButton
            :loading="checking"
            :disabled="!/^[a-zA-Z0-9_.-]{1,80}$/.test(stationId.trim())"
            @click="check"
            ><RefreshCw :size="15" />检查接入状态</NButton
          >
        </div>
        <div v-if="status" role="status">
          <NAlert :type="found?.online ? 'success' : 'info'" :show-icon="false">{{
            status
          }}</NAlert>
        </div>
        <p>配置视频文件或 RTSP，打开预览确认画面，再到“检测应用”中选择模型运行检测。</p>
      </section>
    </div>
    <div class="dialog-actions">
      <NButton @click="emit('close')">关闭</NButton
      ><NButton type="primary" :disabled="!found?.online" @click="configure"
        >配置此工位视频源</NButton
      >
    </div>
  </AppDialog>
</template>

<style scoped>
.onboarding-body {
  padding: 18px 28px 10px;
  display: grid;
  gap: 18px;
}
.intro,
p {
  color: var(--muted);
  font-size: 12px;
  line-height: 1.8;
  margin: 0;
}
section {
  display: grid;
  gap: 12px;
  padding-top: 18px;
  border-top: 1px solid var(--border);
}
h3 {
  display: flex;
  align-items: center;
  gap: 10px;
  margin: 0;
  font-size: 14px;
  font-weight: 600;
  color: var(--text);
}
h3 span {
  width: 24px;
  height: 24px;
  display: grid;
  place-items: center;
  border-radius: 5px;
  background: var(--accent-soft);
  color: var(--accent);
  font-size: 12px;
}
code {
  color: var(--text-secondary);
  font-size: 12px;
  overflow-wrap: anywhere;
}
.pairing-card {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.pairing-card p {
  width: 100%;
}
.pairing-code {
  font-size: 15px;
  user-select: all;
  padding: 10px;
  background: var(--surface-soft);
  border-radius: 6px;
}
.script-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px;
}
.script-grid div {
  display: grid;
  gap: 8px;
  padding: 12px 16px;
  border: 1px solid var(--border);
  border-radius: 6px;
}
small {
  color: var(--subtle);
  font-size: 11px;
}
.connection-card {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  background: var(--surface-soft);
  border-radius: 6px;
  padding: 14px 16px;
}
dl {
  display: grid;
  grid-template-columns: auto 1fr;
  gap: 8px 20px;
  margin: 0;
  font-size: 12px;
}
dt {
  color: var(--subtle);
}
dd {
  margin: 0;
  color: var(--text);
  overflow-wrap: anywhere;
}
.station-label {
  font-size: 12px;
  color: var(--text-secondary);
}
.check-row {
  display: flex;
  gap: 10px;
}
.dialog-actions {
  position: sticky;
  bottom: 0;
  z-index: 1;
  background: var(--surface);
  padding: 18px 28px;
  display: flex;
  justify-content: flex-end;
  gap: 10px;
  border-top: 1px solid var(--border);
}
</style>
