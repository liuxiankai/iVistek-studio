<script setup lang="ts">
import { computed, onUnmounted, reactive, ref, watch } from 'vue'
import {
  NAlert,
  NButton,
  NForm,
  NFormItem,
  NInput,
  NInputNumber,
  NSelect,
  NPopconfirm,
} from 'naive-ui'
import AppDialog from '../../components/AppDialog.vue'
import PagePagination from '../../components/PagePagination.vue'
import { message, request } from '../../lib/http'
import { maxVideoFps, videoWidthOptions } from '../../lib/video'
import type { Page } from '../projects/api'
import type { Station } from '../stations/api'
import type { Application, ApplicationInput, Plugin } from './api'
import PlanEditor from './PlanEditor.vue'
import { newPlan, planInput, routeError } from './plans'

const props = defineProps<{ application?: Application }>()
const emit = defineEmits<{ close: []; saved: [value: Application] }>()
const config = props.application?.config
const values = reactive<ApplicationInput>({
  name: config?.name ?? '',
  plans: config ? JSON.parse(JSON.stringify(config.plans.map(planInput))) : [],
  external_code:
    config?.external_code ?? `app_${crypto.randomUUID().replaceAll('-', '').slice(0, 16)}`,
  station_id: config?.station_id ?? '',
  capture_fps: config?.capture_fps ?? 5,
  capture_width: config?.capture_width ?? 1280,
  duration_seconds: config?.duration_seconds ?? 300,
})
const stations = ref<Station[]>([]),
  plugins = ref<Plugin[]>([])
const selectedPlan = ref(config?.plans[0]?.id ?? '')
const initialized = ref(false)
const planValidity = reactive<Record<string, boolean>>({})
const routesError = computed(() => routeError(values.plans))
const stationPage = ref(1),
  stationPageSize = ref(20),
  stationTotal = ref(0)
function addPlan() {
  let index = values.plans.length + 1
  while (values.plans.some((plan) => plan.inspection_item === `item_${index}`)) index++
  const plan = newPlan(plugins.value, index)
  plan.source_id = values.plans.find((item) => item.id === selectedPlan.value)?.source_id ?? ''
  values.plans.push(plan)
  selectedPlan.value = plan.id
}
function deletePlan(id: string) {
  if (values.plans.length <= 1) return
  values.plans = values.plans.filter((plan) => plan.id !== id)
  delete planValidity[id]
  if (selectedPlan.value === id) selectedPlan.value = values.plans[0]!.id
}
const selectedStation = ref<Station | null>(null)
const busy = ref(false),
  loading = ref(false),
  error = ref('')
const controllers = new Map<string, AbortController>()
let previous = '',
  requestId = ''
function signal(key: string) {
  controllers.get(key)?.abort()
  const controller = new AbortController()
  controllers.set(key, controller)
  return controller.signal
}
async function loadStations() {
  const current = signal('stations')
  try {
    const result = await request<Page<Station>>(
      `/stations?page=${stationPage.value}&page_size=${stationPageSize.value}`,
      {
        signal: current,
      },
    )
    if (!current.aborted) {
      stations.value = result.items
      stationTotal.value = result.total
    }
  } catch (cause) {
    if (!current.aborted) error.value = message(cause)
  }
}
async function loadSource() {
  const current = signal('source')
  selectedStation.value = null
  if (!values.station_id) return
  try {
    const result = await request<Station>(`/stations/${encodeURIComponent(values.station_id)}`, {
      signal: current,
    })
    if (!current.aborted) selectedStation.value = result
  } catch (cause) {
    if (!current.aborted) error.value = message(cause)
  }
}
async function initialize() {
  loading.value = true
  error.value = ''
  const current = signal('plugins')
  await Promise.all([
    loadStations(),
    loadSource(),
    (async () => {
      try {
        const result = await request<Plugin[]>('/detection/plugins', { signal: current })
        if (current.aborted) return
        plugins.value = result
        if (!values.plans.length) addPlan()
        initialized.value = true
      } catch (cause) {
        if (!current.aborted) error.value = message(cause)
      }
    })(),
  ])
  if (!current.aborted) loading.value = false
}
function stationChanged(value: string) {
  if (values.station_id === value) return
  values.station_id = value
  values.plans.forEach((plan) => (plan.source_id = ''))
  void loadSource()
}
const stationOptions = computed(() => [
  ...(config && !stations.value.some((item) => item.id === config.station_id)
    ? [{ label: config.station_name, value: config.station_id }]
    : []),
  ...stations.value.map((item) => ({
    label: `${item.name} · ${item.online ? '在线' : '离线'}`,
    value: item.id,
  })),
])
const ready = computed(
  () =>
    !loading.value &&
    values.name.trim() &&
    values.station_id &&
    values.plans.length > 0 &&
    !routesError.value &&
    values.plans.every((plan) => planValidity[plan.id]),
)
async function save() {
  if (busy.value || !ready.value) return
  busy.value = true
  error.value = ''
  const payload = {
    ...values,
    name: values.name.trim(),
    revision: props.application?.revision ?? 0,
  }
  const serialized = JSON.stringify(payload)
  if (serialized !== previous) {
    previous = serialized
    requestId = crypto.randomUUID()
  }
  try {
    emit(
      'saved',
      await request<Application>(
        props.application ? `/detection/apps/${props.application.id}` : '/detection/apps',
        {
          method: props.application ? 'PUT' : 'POST',
          body: JSON.stringify({ ...payload, request_id: requestId }),
        },
      ),
    )
  } catch (cause) {
    error.value = message(cause)
  } finally {
    busy.value = false
  }
}
watch([stationPage, stationPageSize], () => void loadStations())
void initialize()
onUnmounted(() => controllers.forEach((controller) => controller.abort()))
</script>
<template>
  <AppDialog
    :title="application ? '配置检测应用' : '创建检测应用'"
    :busy="busy"
    wide
    @close="emit('close')"
  >
    <NForm :disabled="busy || loading" label-placement="top" @submit.prevent="save">
      <div class="dialog-body detection-form">
        <NAlert v-if="error" type="error" :show-icon="false" role="alert"
          >{{ error }} <NButton :disabled="busy" @click="initialize">重新加载选项</NButton></NAlert
        >
        <NFormItem label="应用名称"
          ><NInput
            v-model:value="values.name"
            :maxlength="80"
            placeholder="例如：装配工位目标检测"
            :input-props="{ 'aria-label': '应用名称', autofocus: true }"
        /></NFormItem>
        <details class="field-connection-details">
          <summary>现场通信接入（上位机对接时查看）</summary>
          <p class="form-hint">
            应用调用标识用于让上位机选择这个应用。新应用自动生成，日常配置无需填写；已对接设备的应用修改后需要同步更新上位机。
          </p>
          <NFormItem label="应用调用标识">
            <div class="field-stack">
              <NInput
                v-model:value="values.external_code"
                :maxlength="60"
                placeholder="留空时仅支持页面启动"
                :input-props="{ 'aria-label': '应用调用标识' }"
              />
              <small
                >使用英文、数字、下划线、点或短横线，同一工位内唯一。留空时仅支持页面启动。</small
              >
            </div>
          </NFormItem>
        </details>
        <div class="form-section">
          <span>01</span>
          <h3>执行工位</h3>
        </div>
        <div class="form-columns">
          <NFormItem label="执行工位"
            ><div class="field-stack">
              <NSelect
                :value="values.station_id || null"
                :options="stationOptions"
                aria-label="执行工位"
                @update:value="stationChanged"
              /><PagePagination
                v-if="stationTotal"
                :page="stationPage"
                :page-size="stationPageSize"
                :total="stationTotal"
                :busy="busy"
                @change="stationPage = $event"
                @size-change="
                  ($event) => {
                    stationPageSize = $event
                    stationPage = 1
                  }
                "
              /></div
          ></NFormItem>
        </div>
        <p class="form-hint">
          应用绑定一个工位，各方案分别选择项目、模型和该工位的视频源，可共用同一摄像头。 视频文件和
          RTSP 地址在工位管理中维护。
        </p>
        <div class="form-section">
          <span>02</span>
          <h3>检测参数</h3>
        </div>
        <div class="form-columns three">
          <NFormItem label="检测采样帧率（帧/秒）"
            ><NInputNumber
              v-model:value="values.capture_fps"
              :min="1"
              :max="maxVideoFps"
              :precision="0"
              :input-props="{ 'aria-label': '采样帧率' }" /></NFormItem
          ><NFormItem label="检测画面清晰度"
            ><NSelect
              v-model:value="values.capture_width"
              :options="videoWidthOptions(values.capture_width)"
              aria-label="检测画面清晰度" /></NFormItem
          ><NFormItem label="本次时长上限（秒）"
            ><NInputNumber
              v-model:value="values.duration_seconds"
              :min="10"
              :max="3600"
              :precision="0"
              :input-props="{ 'aria-label': '本次时长上限' }"
          /></NFormItem>
        </div>
        <p class="form-hint">
          采样帧率是每秒最多送检的画面数，建议先用 5～10
          帧/秒。推理繁忙时跳过旧帧，不积压；提高上限不保证达到同样的检测帧率。
        </p>
        <p class="form-hint">
          检测画面按所选宽度等比例缩小，不裁剪；720p、1080p、2K 对应 16:9 视频。
          此设置决定传输和显示清晰度；模型检测的输入大小由下方方案的「推理尺寸」控制。
          关闭页面不会停止检测；请点击停止，或等待时长上限自动结束。
        </p>
        <div class="form-section">
          <span>03</span>
          <h3>检测方案</h3>
        </div>
        <p class="form-hint">
          现场通信按应用调用标识选择应用，再按检测项和业务属性选择一条方案。
          每条方案分别配置图像来源与场景规则；模型检测还可选择不同项目的模型。新的有效信号会结束上一轮检测。
        </p>
        <div class="plan-tabs">
          <NButton
            v-for="plan in values.plans"
            :key="plan.id"
            :type="selectedPlan === plan.id ? 'primary' : 'default'"
            :disabled="busy"
            @click="selectedPlan = plan.id"
            >{{ plan.name || '未命名方案' }}{{ planValidity[plan.id] ? '' : ' · 待完善' }}</NButton
          >
          <NButton :disabled="busy || loading || values.plans.length >= 32" @click="addPlan"
            >添加方案</NButton
          >
        </div>
        <NAlert v-if="routesError" type="warning" :show-icon="false">{{ routesError }}</NAlert>
        <template v-for="(plan, index) in values.plans" :key="plan.id">
          <section v-show="selectedPlan === plan.id">
            <PlanEditor
              v-if="initialized"
              v-model="values.plans[index]!"
              :station-id="values.station_id"
              :sources="selectedStation?.sources ?? []"
              :plugins="plugins"
              :saved="config?.plans.find((item) => item.id === plan.id)"
              :disabled="busy || loading"
              :active="selectedPlan === plan.id"
              @valid="planValidity[plan.id] = $event"
            />
            <NPopconfirm v-if="values.plans.length > 1" @positive-click="deletePlan(plan.id)">
              <template #trigger
                ><NButton :disabled="busy" type="error" secondary>删除当前方案</NButton></template
              >删除这条方案及其未保存规则？
            </NPopconfirm>
          </section>
        </template>
      </div>
      <footer class="dialog-footer">
        <NButton :disabled="busy" @click="emit('close')">取消</NButton
        ><NButton attr-type="submit" type="primary" :loading="busy" :disabled="busy || !ready"
          >保存应用</NButton
        >
      </footer>
    </NForm>
  </AppDialog>
</template>
<style scoped>
.field-connection-details {
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 10px 14px;
}
.field-connection-details summary {
  cursor: pointer;
  color: var(--text-secondary);
  font-size: 12px;
}
.field-connection-details[open] summary {
  margin-bottom: 12px;
}
.plan-tabs {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 18px;
  padding: 12px;
  background: var(--surface-soft);
  border: 1px solid var(--border);
  border-radius: 10px;
}
.detection-form {
  max-height: 66vh;
  overflow-y: auto;
  scrollbar-width: thin;
}
.form-columns {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 18px;
}
.form-columns.three {
  grid-template-columns: 1fr 1fr 1fr;
}
.form-section {
  display: flex;
  align-items: center;
  gap: 9px;
  margin: 8px 0 18px;
  border-top: 1px solid var(--border);
  padding-top: 20px;
}
.form-section span {
  font-size: 11px;
  color: var(--accent);
  background: var(--accent-soft);
  width: 26px;
  height: 26px;
  display: grid;
  place-items: center;
  border-radius: 7px;
  font-weight: 600;
}
h3 {
  margin: 0;
  font-size: 14px;
}
.form-hint,
small {
  color: var(--muted);
  font-size: 12px;
}
.form-hint {
  margin: -4px 0 18px;
}
.n-alert {
  margin-bottom: 16px;
}
</style>
