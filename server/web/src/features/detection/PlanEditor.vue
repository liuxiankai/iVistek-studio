<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import { NAlert, NFormItem, NInput, NInputNumber, NSelect, NButton } from 'naive-ui'
import PagePagination from '../../components/PagePagination.vue'
import { message, request } from '../../lib/http'
import type { Page } from '../projects/api'
import type { ModelVersion } from '../training/api'
import type { DetectionCategory, PlanInput, PlanConfig, Plugin } from './api'
import AttributeFields from './AttributeFields.vue'
import PluginBoundary from './plugins/PluginBoundary.vue'
import { useSceneEditor } from './plugins/useSceneEditor'
import { sceneUIRegistry } from './plugins/registry'

const props = defineProps<{
  projectId: string
  stationId: string
  sourceId: string
  plugins: Plugin[]
  saved?: PlanConfig
  disabled: boolean
  active: boolean
}>()
const plan = defineModel<PlanInput>({ required: true })
const emit = defineEmits<{ valid: [value: boolean] }>()
const categories = ref<DetectionCategory[]>([]),
  models = ref<ModelVersion[]>([]),
  total = ref(0),
  page = ref(1)
const loading = ref(false),
  error = ref(''),
  attributesValid = ref(true)
const context = computed(() => ({
  categories: categories.value,
  stationId: props.stationId,
  sourceId: props.sourceId,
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
function reload() {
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
  ...(props.saved && !models.value.some((item) => item.id === props.saved?.model_id)
    ? [{ label: props.saved.model_name, value: props.saved.model_id }]
    : []),
  ...models.value.map((item) => ({ label: item.name, value: item.id })),
])
const pluginOptions = computed(() => [
  ...(props.saved && !props.plugins.some((item) => item.id === props.saved?.plugin_id)
    ? [{ label: `${props.saved.plugin_name}（服务端不可用）`, value: props.saved.plugin_id }]
    : []),
  ...props.plugins
    .filter((item) => item.tasks.includes('detect'))
    .map((item) => ({ label: `${item.name} · ${item.version}`, value: item.id })),
])
let modelsController: AbortController | undefined, categoriesController: AbortController | undefined
async function loadModels() {
  modelsController?.abort()
  const current = (modelsController = new AbortController())
  models.value = []
  total.value = 0
  if (!props.projectId) return
  try {
    const response = await request<Page<ModelVersion>>(
      `/projects/${props.projectId}/models?page=${page.value}`,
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
  if (!entry.value?.needsCategories || !props.projectId || !plan.value.model_id) return
  loading.value = true
  try {
    const response = await request<DetectionCategory[]>(
      `/detection/models/${plan.value.model_id}/categories?project_id=${encodeURIComponent(props.projectId)}`,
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
  () => props.projectId,
  (value, previous) => {
    if (previous && value !== previous) plan.value.model_id = ''
    page.value = 1
    void loadModels()
  },
  { immediate: true },
)
watch(page, () => void loadModels())
watch(
  [() => props.projectId, () => plan.value.model_id, () => plan.value.plugin_id],
  () => void loadCategories(),
  { immediate: true },
)
watch(
  () =>
    !!plan.value.model_id &&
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
  modelsController?.abort()
  categoriesController?.abort()
})
</script>
<template>
  <div class="plan-editor">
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
      <NFormItem label="模型版本"
        ><div class="field-stack">
          <NSelect
            v-model:value="plan.model_id"
            :options="options"
            :disabled="disabled || !projectId"
            aria-label="模型版本"
            placeholder="选择训练完成的模型"
          />
          <PagePagination
            v-if="total > 20"
            :page="page"
            :page-size="20"
            :total="total"
            :busy="disabled"
            @change="page = $event"
          /></div
      ></NFormItem>
      <NFormItem label="场景插件"
        ><NSelect v-model:value="plan.plugin_id" :options="pluginOptions" aria-label="场景插件"
      /></NFormItem>
    </div>
    <div class="columns three">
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
          :options="[320, 640, 960, 1280].map((value) => ({ label: String(value), value }))"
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
  color: #7b8798;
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
