<script setup lang="ts">
import { computed, ref } from 'vue'
import {
  NForm,
  NFormItem,
  NInput,
  NButton,
  NSwitch,
  NSelect,
  NInputNumber,
  NAlert,
  NPopconfirm,
} from 'naive-ui'
import { Plus, Trash2 } from '@lucide/vue'
import AppDialog from '../../components/AppDialog.vue'
import { message, request } from '../../lib/http'
import { maxVideoFps, videoWidthOptions } from '../../lib/video'
import type { Station, VideoSource } from './api'

const props = defineProps<{ station: Station }>()
const emit = defineEmits<{ close: []; saved: [station: Station] }>()
type EditableSource = VideoSource & { password: string | null }
const name = ref(props.station.name)
const enabled = ref(props.station.enabled)
const sources = ref<EditableSource[]>(
  props.station.sources.map((source) => ({ ...source, password: null })),
)
const selected = ref(sources.value[0]?.id ?? '')
const current = computed(() => sources.value.find((source) => source.id === selected.value))
const options = computed(() =>
  sources.value.map((source, index) => ({
    label: source.name || `视频源 ${index + 1}`,
    value: source.id,
  })),
)
const busy = ref(false),
  error = ref('')
let previousBody = '',
  requestId = ''
function add() {
  const source: EditableSource = {
    id: crypto.randomUUID().replaceAll('-', ''),
    name: `视频源 ${sources.value.length + 1}`,
    kind: 'file',
    address: '',
    username: '',
    password: null,
    has_password: false,
    enabled: true,
    loop: true,
    preview_fps: 15,
    preview_width: 1280,
  }
  sources.value.push(source)
  selected.value = source.id
}
function remove() {
  sources.value = sources.value.filter((source) => source.id !== selected.value)
  selected.value = sources.value[0]?.id ?? ''
}
function changeKind(kind: 'file' | 'rtsp' | 'image') {
  if (!current.value) return
  Object.assign(current.value, {
    kind,
    address: '',
    username: '',
    password: '',
    has_password: false,
  })
}
async function save() {
  if (busy.value) return
  error.value = ''
  if (
    !name.value.trim() ||
    sources.value.some((source) => !source.name.trim() || !source.address.trim())
  ) {
    error.value = '请填写工位名称，以及每个视频源的名称和地址。'
    return
  }
  const payload = {
    name: name.value.trim(),
    enabled: enabled.value,
    revision: props.station.revision,
    sources: sources.value.map((source) => ({
      id: source.id,
      kind: source.kind,
      username: source.username,
      password: source.password,
      enabled: source.enabled,
      loop: source.loop,
      preview_fps: source.preview_fps,
      preview_width: source.preview_width,
      name: source.name.trim(),
      address: source.address.trim(),
    })),
  }
  const body = JSON.stringify(payload)
  if (body !== previousBody) {
    previousBody = body
    requestId = crypto.randomUUID()
  }
  busy.value = true
  try {
    const result = await request<Station>(
      `/stations/${encodeURIComponent(props.station.id)}/configuration`,
      {
        method: 'PUT',
        body: JSON.stringify({ ...payload, request_id: requestId }),
      },
    )
    emit('saved', result)
  } catch (cause) {
    error.value = message(cause)
  } finally {
    busy.value = false
  }
}
function close() {
  if (!busy.value) emit('close')
}
</script>
<template>
  <AppDialog title="配置工位" :busy="busy" wide @close="close">
    <div class="dialog-body">
      <NAlert
        v-if="error"
        type="error"
        :show-icon="false"
        role="alert"
        style="margin-bottom: 16px"
        >{{ error }}</NAlert
      >
      <NForm :disabled="busy" label-placement="top">
        <div class="configuration-top">
          <NFormItem label="工位名称"
            ><NInput
              v-model:value="name"
              :maxlength="80"
              :input-props="{ 'aria-label': '工位名称' }"
          /></NFormItem>
          <NFormItem label="工位启用"
            ><NSwitch v-model:value="enabled" aria-label="工位启用"
          /></NFormItem>
        </div>
        <div class="source-editor-heading">
          <h3>
            视频源 <small>{{ sources.length }} / 8</small>
          </h3>
          <NButton :disabled="busy || sources.length >= 8" @click="add"
            ><Plus :size="15" />添加视频源</NButton
          >
        </div>
        <p class="configuration-help">
          配置保存在平台，由工位执行。保存后打开预览，才会连接摄像头、播放视频或读取图片。
        </p>
        <div v-if="sources.length" class="source-selector">
          <NSelect
            v-model:value="selected"
            :options="options"
            :disabled="busy"
            aria-label="编辑视频源"
          />
          <NPopconfirm @positive-click="remove"
            ><template #trigger
              ><NButton :disabled="busy" aria-label="移除视频源"
                ><Trash2 :size="16" /></NButton></template
            >移除此视频源？保存配置后生效。</NPopconfirm
          >
        </div>
        <div v-if="current" :key="current.id" class="source-fields">
          <div class="configuration-top">
            <NFormItem label="视频源名称"
              ><NInput
                v-model:value="current.name"
                :maxlength="80"
                :input-props="{ 'aria-label': '视频源名称' }"
            /></NFormItem>
            <NFormItem label="视频源启用"
              ><NSwitch v-model:value="current.enabled" aria-label="视频源启用"
            /></NFormItem>
          </div>
          <NFormItem label="来源类型"
            ><NSelect
              :value="current.kind"
              :options="[
                { label: '视频文件', value: 'file' },
                { label: '图片文件', value: 'image' },
                { label: 'RTSP 摄像头', value: 'rtsp' },
              ]"
              aria-label="来源类型"
              @update:value="changeKind"
          /></NFormItem>
          <NFormItem :label="current.kind !== 'rtsp' ? '工位上的文件完整路径' : 'RTSP 地址'">
            <NInput
              v-model:value="current.address"
              :maxlength="2048"
              :placeholder="
                current.kind === 'image'
                  ? 'D:\\Images\\sample.jpg 或 /data/images/sample.jpg'
                  : current.kind === 'file'
                    ? 'D:\\Videos\\sample.mp4 或 /data/videos/sample.mp4'
                    : 'rtsp://192.168.1.20:554/stream'
              "
              :input-props="{ 'aria-label': '视频源地址' }"
            />
          </NFormItem>
          <p class="configuration-help">
            {{
              current.kind !== 'rtsp'
                ? '文件必须位于工位电脑上。分开部署时，这不是服务器或浏览器所在电脑的路径。'
                : '地址中不填写账号密码；有认证的摄像头请在下面单独填写。'
            }}
          </p>
          <div v-if="current.kind === 'rtsp'" class="credential-fields">
            <NFormItem label="账号"
              ><NInput
                v-model:value="current.username"
                :maxlength="200"
                :input-props="{ 'aria-label': 'RTSP 账号', autocomplete: 'off' }"
            /></NFormItem>
            <NFormItem label="密码"
              ><div class="password-field">
                <NInput
                  :value="current.password ?? ''"
                  type="password"
                  show-password-on="click"
                  :maxlength="500"
                  :placeholder="
                    current.has_password && current.password === null
                      ? '已保存，留空保留原密码'
                      : '未设置密码'
                  "
                  :input-props="{ 'aria-label': 'RTSP 密码', autocomplete: 'new-password' }"
                  @update:value="current.password = $event || (current.has_password ? null : '')"
                /><NButton :disabled="busy" @click="current.password = ''">清除密码</NButton>
              </div></NFormItem
            >
          </div>
          <div class="preview-settings">
            <NFormItem label="预览帧率（帧/秒）"
              ><NInputNumber
                v-model:value="current.preview_fps"
                :min="1"
                :max="maxVideoFps"
                :precision="0"
                :input-props="{ 'aria-label': '预览帧率' }"
            /></NFormItem>
            <NFormItem label="预览画面清晰度"
              ><NSelect
                v-model:value="current.preview_width"
                :options="videoWidthOptions(current.preview_width)"
                aria-label="预览画面清晰度"
            /></NFormItem>
            <NFormItem v-if="current.kind === 'file'" label="循环播放"
              ><NSwitch v-model:value="current.loop" aria-label="循环播放"
            /></NFormItem>
          </div>
          <p class="form-hint">
            仅影响工位预览，不改变原视频或检测配置。建议 15～25 帧/秒，最高
            30；实际速度取决于视频源与网络。
          </p>
          <p class="form-hint">
            清晰度按画面宽度限制，保持比例、不裁剪、不放大小图；720p、1080p、2K 对应常见的 16:9
            视频。 例如 1920×1080 选择 1280 后，预览为 1280×720。
          </p>
        </div>
        <div v-else class="configuration-empty">还没有视频源，添加后即可测试现场画面。</div>
      </NForm>
    </div>
    <footer class="dialog-footer">
      <NButton :disabled="busy" @click="close">取消</NButton
      ><NButton type="primary" :loading="busy" :disabled="busy" @click="save">保存配置</NButton>
    </footer>
  </AppDialog>
</template>
<style scoped>
.configuration-top {
  display: grid;
  grid-template-columns: 1fr 120px;
  gap: 24px;
}
.source-editor-heading,
.source-selector,
.configuration-actions {
  display: flex;
  align-items: center;
  gap: 12px;
}
.source-editor-heading {
  justify-content: space-between;
  border-top: 1px solid var(--border);
  padding-top: 16px;
}
h3 {
  margin: 0;
  font-size: 15px;
}
small,
.configuration-help {
  color: var(--muted);
  font-weight: normal;
}
.configuration-help {
  font-size: 12px;
  margin: 0 0 16px;
}
.source-selector {
  margin-bottom: 18px;
}
.source-fields {
  max-height: 49vh;
  overflow-y: auto;
  padding-right: 6px;
}
.credential-fields {
  display: grid;
  grid-template-columns: 1fr 2fr;
  gap: 16px;
}
.password-field {
  display: flex;
  gap: 8px;
  width: 100%;
}
.preview-settings {
  display: grid;
  grid-template-columns: 1fr 1fr 1fr;
  gap: 16px;
}
.configuration-actions {
  justify-content: flex-end;
}
.configuration-empty {
  padding: 28px;
  background: var(--surface-soft);
  text-align: center;
  color: var(--muted);
}
</style>
