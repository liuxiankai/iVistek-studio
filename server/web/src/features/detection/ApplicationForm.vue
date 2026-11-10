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
import type { Page, Project } from '../projects/api'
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
  external_code: config?.external_code ?? '',
  project_id: config?.project_id ?? '',
  station_id: config?.station_id ?? '',
  source_id: config?.source_id ?? '',
  capture_fps: config?.capture_fps ?? 5,
  capture_width: config?.capture_width ?? 1280,
  duration_seconds: config?.duration_seconds ?? 300,
})
const projects = ref<Project[]>([]),
  stations = ref<Station[]>([]),
  plugins = ref<Plugin[]>([])
const selectedPlan = ref(config?.plans[0]?.id ?? '')
const initialized = ref(false)
const planValidity = reactive<Record<string, boolean>>({})
const routesError = computed(() => routeError(values.plans))
const stationPage = ref(1),
  stationTotal = ref(0)
function addPlan() {
  let index = values.plans.length + 1
  while (values.plans.some((plan) => plan.inspection_item === `item_${index}`)) index++
  const plan = newPlan(plugins.value, index)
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
async function loadProjects(search = '') {
  const current = signal('projects')
  try {
    const result = await request<Page<Project>>(
      `/projects?archived=false&page=1&page_size=50&search=${encodeURIComponent(search)}`,
      { signal: current },
    )
    if (!current.aborted) projects.value = result.items
  } catch (cause) {
    if (!current.aborted) error.value = message(cause)
  }
}
async function loadStations() {
  const current = signal('stations')
  try {
    const result = await request<Page<Station>>(`/stations?page=${stationPage.value}`, {
      signal: current,
    })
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
    loadProjects(),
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
function projectChanged(value: string) {
  values.project_id = value
}
function stationChanged(value: string) {
  values.station_id = value
  values.source_id = ''
  void loadSource()
}
const projectOptions = computed(() => [
  ...(config && !projects.value.some((item) => item.id === config.project_id)
    ? [{ label: config.project_name, value: config.project_id }]
    : []),
  ...projects.value.map((item) => ({ label: item.name, value: item.id })),
])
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
    values.project_id &&
    values.station_id &&
    values.source_id &&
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
watch(stationPage, () => void loadStations())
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
        <NFormItem label="上位机检测指令码（可选）">
          <div class="field-stack">
            <NInput
              v-model:value="values.external_code"
              :maxlength="60"
              placeholder="例如 LINE_A"
              :input-props="{ 'aria-label': '上位机检测指令码' }"
            />
            <small
              >使用英文、数字、下划线、点或短横线，同一工位内唯一。留空时仅支持页面启动。</small
            >
          </div>
        </NFormItem>
        <div class="form-section">
          <span>01</span>
          <h3>所属项目</h3>
        </div>
        <div class="form-columns">
          <NFormItem label="所属项目"
            ><NSelect
              :value="values.project_id || null"
              :options="projectOptions"
              filterable
              remote
              :disabled="!!application || busy || loading"
              placeholder="输入名称搜索项目"
              aria-label="所属项目"
              @search="loadProjects"
              @update:value="projectChanged"
          /></NFormItem>
        </div>
        <div class="form-section">
          <span>02</span>
          <h3>工位与视频</h3>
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
                v-if="stationTotal > 20"
                :page="stationPage"
                :page-size="20"
                :total="stationTotal"
                :busy="busy"
                @change="stationPage = $event"
              /></div></NFormItem
          ><NFormItem label="视频源"
            ><NSelect
              v-model:value="values.source_id"
              :options="
                selectedStation?.sources.map((item) => ({
                  label: `${item.name}${item.enabled ? '' : '（已停用）'}`,
                  value: item.id,
                  disabled: !item.enabled,
                })) ?? []
              "
              :disabled="!selectedStation || busy"
              aria-label="视频源"
          /></NFormItem>
        </div>
        <p class="form-hint">
          视频文件和 RTSP 地址在工位管理中维护。启动时工位需在线并应用最新配置。
        </p>
        <div class="form-section">
          <span>03</span>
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
          此设置决定传输和显示清晰度，模型实际输入大小由下方方案的「推理尺寸」控制。
          关闭页面不会停止检测；请点击停止，或等待时长上限自动结束。
        </p>
        <div class="form-section">
          <span>04</span>
          <h3>检测方案</h3>
        </div>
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
              :project-id="values.project_id"
              :station-id="values.station_id"
              :source-id="values.source_id"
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
.plan-tabs {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 18px;
}
.detection-form {
  max-height: 66vh;
  overflow-y: auto;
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
  margin: 5px 0 16px;
  border-top: 1px solid #e5eaf0;
  padding-top: 16px;
}
.form-section span {
  font-size: 11px;
  color: #3970c5;
  background: #edf4ff;
  padding: 3px 6px;
  border-radius: 4px;
}
h3 {
  margin: 0;
  font-size: 14px;
}
.form-hint,
small {
  color: #7b8798;
  font-size: 12px;
}
.form-hint {
  margin: -4px 0 18px;
}
.n-alert {
  margin-bottom: 16px;
}
</style>
