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
  stationId = ref('station-local')
const error = ref(''),
  status = ref(''),
  checking = ref(false),
  found = ref<Station>()
const copied = ref(false)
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
        <template v-if="mode === 'local'">
          <p>
            运行项目中的 <code>deploy/start.cmd</code> 可同时启动两端，默认工位编号为
            <code>station-local</code>。Linux 使用 <code>bash deploy/start.sh</code>。
          </p>
          <p>
            如果两端已经一起启动，直接在下方检查接入状态。需要单独配置时，可使用下面的工位设置入口；先停止原窗口中的工位，避免重复启动。
          </p>
        </template>
        <p v-else>
          在工位电脑准备本项目源码和
          uv，运行下面的脚本。它会安装工位依赖并打开本机设置页，不需要安装训练模型或网页开发环境。
        </p>
        <div class="script-grid">
          <div><small>Windows 工位设置</small><code>deploy/setup-station.cmd</code></div>
          <div><small>Linux 工位设置</small><code>bash deploy/setup-station.sh</code></div>
        </div>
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
          在工位设置页填写独立工位编号、平台信息和接入凭据。点击“测试连接”，通过后点击“保存并启动工位”。
        </p>
        <p>
          单独启动时，凭据须与服务端的
          <code>{{ connection?.token_env || 'IVISTEK_RPC_TOKEN' }}</code>
          一致，由部署人员提供；一键组合启动的临时凭据不能复用于独立启动。凭据不会在本页面显示。
        </p>
        <p v-if="mode === 'remote'">
          跨电脑必须启用证书连接。工位证书身份须等于工位编号，并由服务端允许；视频文件路径及证书路径均指工位电脑上的文件。
        </p>
      </section>
      <section>
        <h3><span>3</span>确认注册并配置视频源</h3>
        <label class="station-label" for="onboarding-station">要检查的工位编号</label>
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
  color: #718096;
  font-size: 12px;
  line-height: 1.8;
  margin: 0;
}
section {
  display: grid;
  gap: 12px;
  padding-top: 18px;
  border-top: 1px solid #edf0f5;
}
h3 {
  display: flex;
  align-items: center;
  gap: 10px;
  margin: 0;
  font-size: 14px;
  font-weight: 600;
  color: #34445a;
}
h3 span {
  width: 24px;
  height: 24px;
  display: grid;
  place-items: center;
  border-radius: 5px;
  background: #edf4ff;
  color: #2563eb;
  font-size: 12px;
}
code {
  color: #425976;
  font-size: 12px;
  overflow-wrap: anywhere;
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
  border: 1px solid #e3e8ef;
  border-radius: 6px;
}
small {
  color: #8290a2;
  font-size: 11px;
}
.connection-card {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  background: #f5f8fc;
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
  color: #8290a2;
}
dd {
  margin: 0;
  color: #34445a;
  overflow-wrap: anywhere;
}
.station-label {
  font-size: 12px;
  color: #506077;
}
.check-row {
  display: flex;
  gap: 10px;
}
.dialog-actions {
  position: sticky;
  bottom: 0;
  z-index: 1;
  background: white;
  padding: 18px 28px;
  display: flex;
  justify-content: flex-end;
  gap: 10px;
  border-top: 1px solid #edf0f5;
}
</style>
