<script setup lang="ts">
import { computed, onUnmounted, reactive, ref } from 'vue'
import {
  NAlert,
  NButton,
  NForm,
  NFormItem,
  NInput,
  NInputNumber,
  NSwitch,
  NTag,
  useMessage,
} from 'naive-ui'
import AppDialog from '../../components/AppDialog.vue'
import { message, request } from '../../lib/http'

interface Configuration {
  enabled: boolean
  host: string
  tcp_port: number
  twin_enabled: boolean
  twin_port: number
  has_token: boolean
  revision: number
  applied_revision: number
  protocol: number
  state: string
  error: string
  online: boolean
}
const props = defineProps<{ stationId: string; stationName: string }>()
const emit = defineEmits<{ close: [] }>()
const toast = useMessage()
const current = ref<Configuration>(),
  error = ref(''),
  loadError = ref(''),
  saving = ref(false),
  loading = ref(true)
const values = reactive({
  enabled: false,
  host: '127.0.0.1',
  tcp_port: 18800,
  twin_enabled: false,
  twin_port: 18801,
  token: '',
})
const revision = ref(0)
const conflict = computed(() => !!current.value && current.value.revision !== revision.value)
const state = computed(() => {
  if (loadError.value) return '状态读取失败'
  const config = current.value
  if (!config) return '正在读取'
  if (!config.online) return '工位离线'
  if (config.protocol !== 1) return '请升级工位程序'
  if (config.revision !== config.applied_revision) return '等待工位应用'
  return (
    (
      {
        disabled: '未启用',
        listening: '端口已监听',
        error: '通信异常',
        paused: '通信暂停',
      } as Record<string, string>
    )[config.state] ?? '等待状态'
  )
})
const endpoint = `/stations/${encodeURIComponent(props.stationId)}/communication`
const controller = new AbortController()
let timer: ReturnType<typeof setTimeout> | undefined
let signature = '',
  requestId = ''
function fill(config: Configuration) {
  Object.assign(values, {
    enabled: config.enabled,
    host: config.host,
    tcp_port: config.tcp_port,
    twin_enabled: config.twin_enabled,
    twin_port: config.twin_port,
    token: '',
  })
  revision.value = config.revision
}
async function load(initial = false) {
  clearTimeout(timer)
  try {
    const value = await request<Configuration>(endpoint, {
      signal: controller.signal,
      timeoutMs: 5000,
    })
    if (controller.signal.aborted || saving.value) return
    if (current.value && value.revision < current.value.revision) return
    if (initial || !current.value) fill(value)
    current.value = value
    loadError.value = ''
  } catch (cause) {
    if (!controller.signal.aborted) loadError.value = message(cause)
  } finally {
    loading.value = false
    if (!controller.signal.aborted) timer = setTimeout(() => void load(), 2000)
  }
}
function generate() {
  values.token = Array.from(crypto.getRandomValues(new Uint8Array(24)), (byte) =>
    byte.toString(16).padStart(2, '0'),
  ).join('')
}
async function copy() {
  try {
    await navigator.clipboard.writeText(values.token)
    toast.success('已复制新凭据，请保存配置后用于现场连接')
  } catch {
    toast.error('复制失败，请手动复制凭据')
  }
}
async function save() {
  if (saving.value || conflict.value) return
  saving.value = true
  const payload = {
    ...values,
    host: values.host.trim(),
    token: values.token || null,
    revision: revision.value,
  }
  const serialized = JSON.stringify(payload)
  if (serialized !== signature) {
    signature = serialized
    requestId = crypto.randomUUID()
  }
  try {
    const value = await request<Configuration>(endpoint, {
      method: 'PUT',
      body: JSON.stringify({ ...payload, request_id: requestId }),
      signal: controller.signal,
    })
    current.value = value
    fill(value)
    signature = ''
    toast.success('通信配置已保存，等待工位应用')
    error.value = ''
  } catch (cause) {
    error.value = message(cause)
  } finally {
    saving.value = false
  }
}
void load(true)
onUnmounted(() => {
  controller.abort()
  clearTimeout(timer)
})
</script>

<template>
  <AppDialog title="现场通信" :busy="saving" wide @close="emit('close')">
    <div class="dialog-body communication-form">
      <div class="communication-heading">
        <div>
          <strong>{{ stationName }}</strong>
          <p>上位机发起检测，数字孪生订阅零件与判定结果。</p>
        </div>
        <NTag :type="current?.state === 'error' ? 'error' : 'default'" :bordered="false">{{
          state
        }}</NTag>
      </div>
      <NAlert v-if="error" type="error" :show-icon="false" role="alert"
        >{{ error }} <NButton v-if="!current" @click="load(true)">重试</NButton></NAlert
      >
      <NAlert v-if="loadError" type="error" :show-icon="false" role="alert"
        >{{ loadError }} <NButton v-if="!current" @click="load(true)">重试</NButton></NAlert
      >
      <NAlert v-if="current?.error" type="warning" :show-icon="false">{{ current.error }}</NAlert>
      <NAlert v-if="conflict" type="warning" :show-icon="false"
        >配置已在其他页面更新，请重新打开弹窗再编辑。</NAlert
      >
      <NForm
        v-if="current"
        :disabled="saving || loading || conflict"
        label-placement="top"
        @submit.prevent="save"
      >
        <NFormItem label="启用现场通信"
          ><NSwitch v-model:value="values.enabled" aria-label="启用现场通信"
        /></NFormItem>
        <div class="communication-columns">
          <NFormItem label="工位监听地址"
            ><NInput
              v-model:value="values.host"
              placeholder="127.0.0.1"
              :input-props="{ 'aria-label': '工位监听地址' }"
          /></NFormItem>
          <NFormItem label="上位机 TCP 端口"
            ><NInputNumber
              v-model:value="values.tcp_port"
              :min="1024"
              :max="65535"
              :precision="0"
              :show-button="false"
              :input-props="{ 'aria-label': '上位机 TCP 端口' }"
          /></NFormItem>
        </div>
        <p class="communication-hint">
          同一电脑使用 127.0.0.1。跨电脑连接时填写工位网卡 IP，并在工位部署配置中准备双向 TLS 证书。
        </p>
        <NFormItem label="现场通信凭据">
          <div class="communication-credential">
            <NInput
              v-model:value="values.token"
              type="password"
              show-password-on="click"
              :maxlength="128"
              :placeholder="
                current.has_token ? '已设置，留空保持原凭据' : '请生成并复制凭据给上位机和数字孪生'
              "
              :input-props="{ 'aria-label': '现场通信凭据', autocomplete: 'new-password' }"
            />
            <NButton @click="generate">生成新凭据</NButton
            ><NButton :disabled="!values.token" @click="copy">复制</NButton>
          </div>
        </NFormItem>
        <div class="communication-columns">
          <NFormItem label="数字孪生结果订阅"
            ><NSwitch v-model:value="values.twin_enabled" aria-label="数字孪生结果订阅"
          /></NFormItem>
          <NFormItem v-if="values.twin_enabled" label="数字孪生 WebSocket 端口"
            ><NInputNumber
              v-model:value="values.twin_port"
              :min="1024"
              :max="65535"
              :precision="0"
              :show-button="false"
              :input-props="{ 'aria-label': '数字孪生 WebSocket 端口' }"
          /></NFormItem>
        </div>
      </NForm>
      <div class="communication-guide">
        <strong>连接流程</strong>
        <ol>
          <li>在检测应用中选择此工位，并填写唯一的上位机检测指令码。</li>
          <li>上位机连接 TCP 端口，先验证凭据，再发送指令码、产品编号和本次请求编号。</li>
          <li>平台使用应用绑定的模型、视频源和插件检测，结果通过原连接返回。</li>
          <li>数字孪生验证凭据后，用同一个请求编号订阅结果。实时检测画面在检测应用页面查看。</li>
        </ol>
        <p>端口已监听表示可接受连接。重连后用原请求编号查询，重复启动不会重复创建任务。</p>
      </div>
      <p class="communication-hint">
        保存会断开现有现场连接，并结束由上位机发起的进行中检测。请先复制新凭据，保存后不再显示。
      </p>
    </div>
    <footer class="dialog-footer">
      <NButton :disabled="saving" @click="emit('close')">关闭</NButton
      ><NButton
        type="primary"
        :loading="saving"
        :disabled="!current || loading || conflict"
        @click="save"
        >保存通信配置</NButton
      >
    </footer>
  </AppDialog>
</template>

<style scoped>
.communication-form {
  display: grid;
  gap: 16px;
}
.communication-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 20px;
}
.communication-heading p,
.communication-hint {
  margin: 6px 0 14px;
  color: var(--muted);
  font-size: 12px;
  line-height: 1.7;
}
.communication-columns {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 20px;
  align-items: start;
}
.communication-credential {
  display: flex;
  width: 100%;
  gap: 8px;
}
.communication-guide {
  background: var(--surface-soft);
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 16px 20px;
  color: var(--text-secondary);
  font-size: 13px;
}
.communication-guide ol {
  margin: 10px 0;
  padding-left: 20px;
  line-height: 1.9;
}
.communication-guide p {
  margin-bottom: 0;
  font-size: 12px;
  color: var(--muted);
}
.n-input-number {
  width: 100%;
}
</style>
