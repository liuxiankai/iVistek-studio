<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import { NAlert, NFormItem, NInput, NInputNumber, NSelect, NButton } from 'naive-ui'
import PagePagination from '../../components/PagePagination.vue'
import { message, request } from '../../lib/http'
import type { Page, Project } from '../projects/api'
import type { VideoSource } from '../stations/api'
import type { ModelVersion } from '../training/api'
import ModelInputSizeHint from '../training/ModelInputSizeHint.vue'
import { inputSizeOptions } from '../training/modelInputSize'
import type { DetectionCategory, PlanInput, PlanConfig, Plugin } from './api'
import AttributeFields from './AttributeFields.vue'
import PluginBoundary from './plugins/PluginBoundary.vue'
import { useSceneEditor } from './plugins/useSceneEditor'
import { sceneUIRegistry } from './plugins/registry'

const props = defineProps<{
  stationId: string
  sources: VideoSource[]
  plugins: Plugin[]
  saved?: PlanConfig
  disabled: boolean
  active: boolean
}>()
const plan = defineModel<PlanInput>({ required: true })
const emit = defineEmits<{ valid: [value: boolean] }>()
const projects = ref<Project[]>([])
const projectOptions = computed(() => [
  ...(props.saved && !projects.value.some((item) => item.id === props.saved?.project_id)
    ? [{ label: props.saved.project_name, value: props.saved.project_id }]
    : []),
  ...projects.value.map((item) => ({ label: item.name, value: item.id })),
])
const sourceOptions = computed(() =>
  props.sources.map((item) => ({
    label: `${item.name}${item.enabled ? '' : '（已停用）'}`,
    value: item.id,
    disabled: !item.enabled,
  })),
)
const categories = ref<DetectionCategory[]>([]),
  models = ref<ModelVersion[]>([]),
  total = ref(0),
  page = ref(1),
  pageSize = ref(20)
const loading = ref(false),
  error = ref(''),
  attributesValid = ref(true)
const context = computed(() => ({
  categories: categories.value,
  stationId: props.stationId,
  sourceId: plan.value.source_id,
}))
const {
  entry,
  manifest,
  configuration,
  error: pluginError,
  validation,
  ready,
  generation,
  componentFailed,
  reset,
  canReset,
} = useSceneEditor(
  plan.value,
  computed(() => props.plugins),
  context,
  sceneUIRegistry,
  props.saved,
)
const needsModel = computed(() => !manifest.value?.capabilities.inputs.includes('image'))
const modelTrainingSize = computed(
  () => models.value.find((item) => item.id === plan.value.model_id)?.image_size,
)
watch(
  needsModel,
  (required) => {
    if (!required) {
      plan.value.project_id = ''
      plan.value.model_id = ''
    }
  },
  { immediate: true },
)
function reload() {
  void loadProjects()
  void loadModels()
  void loadCategories()
}
watch(
  configuration,
  (value) => {
    plan.value.plugin_config = value
  },
  { deep: true, immediate: true },
)
const options = computed(() => [
  ...(props.saved &&
  props.saved.project_id === plan.value.project_id &&
  !models.value.some((item) => item.id === props.saved?.model_id)
    ? [{ label: props.saved.model_name, value: props.saved.model_id }]
    : []),
  ...models.value.map((item) => ({ label: item.name, value: item.id })),
])
const pluginOptions = computed(() => [
  ...(props.saved && !props.plugins.some((item) => item.id === props.saved?.plugin_id)
    ? [{ label: `${props.saved.plugin_name}（服务端不可用）`, value: props.saved.plugin_id }]
    : []),
  ...props.plugins
    .filter((item) => item.tasks.some((task) => task === 'detect' || task === 'image'))
    .map((item) => ({ label: `${item.name} · ${item.version}`, value: item.id })),
])
let modelsController: AbortController | undefined,
  categoriesController: AbortController | undefined,
  projectsController: AbortController | undefined
async function loadProjects(search = '') {
  projectsController?.abort()
  const current = (projectsController = new AbortController())
  try {
    const result = await request<Page<Project>>(
      `/projects?archived=false&page=1&page_size=50&search=${encodeURIComponent(search)}`,
      { signal: current.signal },
    )
    if (!current.signal.aborted) projects.value = result.items
  } catch (cause) {
    if (!current.signal.aborted) error.value = message(cause)
  }
}
async function loadModels() {
  modelsController?.abort()
  const current = (modelsController = new AbortController())
  models.value = []
  total.value = 0
  if (!plan.value.project_id) return
  try {
    const response = await request<Page<ModelVersion>>(
      `/projects/${plan.value.project_id}/models?page=${page.value}&page_size=${pageSize.value}`,
      { signal: current.signal },
    )
    if (!current.signal.aborted) {
      models.value = response.items
      total.value = response.total
    }
  } catch (cause) {
    if (!current.signal.aborted) error.value = message(cause)
  }
}
async function loadCategories() {
  categoriesController?.abort()
  const current = (categoriesController = new AbortController())
  categories.value = []
  loading.value = false
  error.value = ''
  if (!entry.value?.needsCategories || !plan.value.project_id || !plan.value.model_id) return
  loading.value = true
  try {
    const response = await request<DetectionCategory[]>(
      `/detection/models/${plan.value.model_id}/categories?project_id=${encodeURIComponent(plan.value.project_id)}`,
      { signal: current.signal },
    )
    if (!current.signal.aborted) categories.value = response
  } catch (cause) {
    if (!current.signal.aborted) error.value = message(cause)
  } finally {
    if (!current.signal.aborted) loading.value = false
  }
}
watch(
  () => plan.value.project_id,
  (value, previous) => {
    if (previous && value !== previous) plan.value.model_id = ''
    page.value = 1
    void loadModels()
  },
  { immediate: true },
)
watch([page, pageSize], () => void loadModels())
watch(
  [() => plan.value.project_id, () => plan.value.model_id, () => plan.value.plugin_id],
  () => void loadCategories(),
  { immediate: true },
)
watch(
  () =>
    (!needsModel.value || !!plan.value.project_id) &&
    props.sources.some((source) => source.id === plan.value.source_id && source.enabled) &&
    (!needsModel.value || !!plan.value.model_id) &&
    !!plan.value.name.trim() &&
    /^[A-Za-z0-9_.-]{1,60}$/.test(plan.value.inspection_item) &&
    attributesValid.value &&
    ready.value &&
    !loading.value &&
    (!entry.value?.needsCategories || categories.value.length > 0),
  (value) => emit('valid', value),
  { immediate: true },
)
onUnmounted(() => {
  projectsController?.abort()
  modelsController?.abort()
  categoriesController?.abort()
})
void loadProjects()
</script>
<template>
  <div class="plan-editor">
    <NFormItem label="场景插件"
      ><NSelect v-model:value="plan.plugin_id" :options="pluginOptions" aria-label="场景插件"
    /></NFormItem>
    <p v-if="!needsModel" class="hint">此场景直接检查采集图像，无需选择项目和模型。</p>
    <div class="columns">
      <NFormItem label="方案名称"
        ><NInput
          v-model:value="plan.name"
          :maxlength="80"
          :input-props="{ 'aria-label': '方案名称' }"
      /></NFormItem>
      <NFormItem label="检测项编号"
        ><NInput
          v-model:value="plan.inspection_item"
          :maxlength="60"
          placeholder="例如 appearance、side_1"
          :input-props="{ 'aria-label': '检测项编号' }"
      /></NFormItem>
    </div>
    <NFormItem label="业务属性匹配条件"
      ><AttributeFields v-model="plan.match" :disabled="disabled" @valid="attributesValid = $event"
    /></NFormItem>
    <p class="hint">
      所有条件同时相等才匹配，区分大小写。无条件表示该检测项的全部请求；同一检测项的方案不能有重叠条件。
    </p>
    <div class="columns">
      <NFormItem v-if="needsModel" label="模型所属项目">
        <NSelect
          v-model:value="plan.project_id"
          :options="projectOptions"
          filterable
          remote
          :disabled="disabled"
          placeholder="搜索此方案使用的项目"
          aria-label="模型所属项目"
          @search="loadProjects"
        />
      </NFormItem>
      <NFormItem label="视频源">
        <NSelect
          v-model:value="plan.source_id"
          :options="sourceOptions"
          :disabled="disabled || !stationId"
          placeholder="选择执行工位的视频源"
          aria-label="视频源"
        />
      </NFormItem>
    </div>
    <div class="columns">
      <NFormItem v-if="needsModel" label="模型版本"
        ><div class="field-stack">
          <NSelect
            v-model:value="plan.model_id"
            :options="options"
            :disabled="disabled || !plan.project_id"
            aria-label="模型版本"
            placeholder="选择训练完成的模型"
          />
          <PagePagination
            v-if="total"
            :page="page"
            :page-size="pageSize"
            :total="total"
            :busy="disabled"
            @change="page = $event"
            @size-change="
              ($event) => {
                pageSize = $event
                page = 1
              }
            "
          /></div
      ></NFormItem>
    </div>
    <div v-if="needsModel" class="columns three">
      <NFormItem label="置信度阈值"
        ><NInputNumber
          v-model:value="plan.confidence"
          :min="0.001"
          :max="1"
          :step="0.05"
          :precision="3"
          :input-props="{ 'aria-label': '置信度阈值' }"
      /></NFormItem>
      <NFormItem label="推理尺寸"
        ><NSelect
          v-model:value="plan.image_size"
          :options="inputSizeOptions(modelTrainingSize)"
          aria-label="推理尺寸"
      /></NFormItem>
      <NFormItem label="推理设备"
        ><NSelect
          v-model:value="plan.device"
          :options="[
            { label: '自动选择', value: 'auto' },
            { label: 'CPU', value: 'cpu' },
            ...Array.from({ length: 10 }, (_, index) => ({
              label: `GPU ${index}`,
              value: String(index),
            })),
          ]"
          aria-label="推理设备"
      /></NFormItem>
    </div>
    <NAlert v-if="error" type="error" :show-icon="false"
      >{{ error }} <NButton :disabled="disabled" @click="reload">重新加载</NButton></NAlert
    >
    <ModelInputSizeHint
      v-if="needsModel"
      :training-size="modelTrainingSize"
      :current-size="plan.image_size"
      :disabled="disabled"
      @apply="plan.image_size = $event"
    />
    <h3>{{ entry?.configurationTitle ?? '场景规则' }}</h3>
    <NAlert v-if="pluginError" type="warning" :show-icon="false" role="alert"
      >{{ pluginError }}
      <NButton v-if="canReset" :disabled="disabled" @click="reset">重新配置场景规则</NButton>
    </NAlert>
    <template v-else>
      <NAlert
        v-if="saved?.plugin_id === plan.plugin_id && saved.plugin_version !== manifest?.version"
        type="info"
        :show-icon="false"
        >插件实现版本已更新。请核对原规则，保存后应用将使用当前插件版本。</NAlert
      >
      <p v-if="loading" class="hint">正在读取模型训练时的类别…</p>
      <NAlert
        v-else-if="entry?.needsCategories && !categories.length"
        type="info"
        :show-icon="false"
        >先选择项目和已训练模型，才能配置场景类别。</NAlert
      >
      <PluginBoundary v-else :key="generation" @failed="componentFailed = true">
        <component
          :is="entry.configurationComponent"
          v-if="entry?.configurationComponent && active"
          v-model="configuration"
          :context="context"
          :disabled="disabled"
        />
        <p v-else class="hint">此场景无需额外配置。</p>
      </PluginBoundary>
      <p v-if="validation" class="hint" role="status">{{ validation }}</p>
    </template>
  </div>
</template>
<style scoped>
.columns {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 18px;
}
.three {
  grid-template-columns: 1fr 1fr 1fr;
}
.hint {
  color: var(--muted);
  font-size: 12px;
  line-height: 1.7;
}
h3 {
  font-size: 14px;
  margin: 8px 0 16px;
}
.n-alert {
  margin-bottom: 12px;
}
</style>
