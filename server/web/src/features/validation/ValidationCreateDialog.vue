<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { NAlert, NButton, NInput, NInputNumber, NSelect } from 'naive-ui'
import AppDialog from '../../components/AppDialog.vue'
import { request, message } from '../../lib/http'
import { projectPath, type Page } from '../projects/api'
import type { DatasetVersion } from '../datasets/api'
import type { ModelVersion, TrainingEnvironment } from '../training/api'
import ModelInputSizeHint from '../training/ModelInputSizeHint.vue'
import type { ValidationOptions, ValidationRun } from './api'

const props = defineProps<{
  projectId: string
  retry?: ValidationRun | null
  modelId?: string
  comparisonBase?: ValidationRun | null
}>()
const emit = defineEmits<{ close: []; created: [run: ValidationRun] }>()
const source = props.comparisonBase ?? props.retry
const form = ref<ValidationOptions>(
  source
    ? {
        ...source.options,
        request_id: crypto.randomUUID(),
        name: `${source.name.slice(0, 70)} ${props.comparisonBase ? '对比' : '重试'}`,
        model_id: props.comparisonBase ? (props.modelId ?? '') : source.model_id,
        comparison_base_id: props.comparisonBase?.id ?? null,
        dataset_id: source.dataset_id,
      }
    : {
        request_id: crypto.randomUUID(),
        name: '',
        model_id: props.modelId ?? '',
        dataset_id: '',
        split: 'val',
        confidence: 0.25,
        match_iou: 0.5,
        image_size: 640,
        device: 'auto',
      },
)
const models = ref<ModelVersion[]>([]),
  datasets = ref<DatasetVersion[]>([])
const modelPage = ref(0),
  datasetPage = ref(0),
  modelTotal = ref(0),
  datasetTotal = ref(0)
const busy = ref(false),
  loading = ref(false),
  error = ref(''),
  environment = ref<TrainingEnvironment | null>(null)
const controller = new AbortController(),
  base = projectPath(props.projectId)
const selectedDataset = computed(() =>
  datasets.value.find((item) => item.id === form.value.dataset_id),
)
const imageCount = computed(() => selectedDataset.value?.report.splits[form.value.split] ?? 0)
const modelTrainingSize = computed(
  () => models.value.find((item) => item.id === form.value.model_id)?.image_size,
)
const modelOptions = computed(() =>
  models.value
    .filter((item) => item.id !== props.comparisonBase?.model_id)
    .map((item) => ({ value: item.id, label: item.name })),
)
const valid = computed(
  () =>
    form.value.name.trim() &&
    form.value.model_id &&
    imageCount.value > 0 &&
    form.value.confidence >= 0.001 &&
    form.value.confidence <= 1 &&
    form.value.match_iou > 0 &&
    form.value.match_iou <= 1 &&
    form.value.image_size >= 64 &&
    form.value.image_size <= 1280 &&
    form.value.image_size % 32 === 0,
)
watch(
  () => [
    form.value.name,
    form.value.model_id,
    form.value.dataset_id,
    form.value.split,
    form.value.confidence,
    form.value.match_iou,
    form.value.image_size,
    form.value.device,
  ],
  () => {
    form.value.request_id = crypto.randomUUID()
  },
)

async function more(kind: 'models' | 'datasets') {
  if (loading.value) return
  loading.value = true
  error.value = ''
  try {
    if (kind === 'models') {
      const result = await request<Page<ModelVersion>>(
        `${base}/models?page=${modelPage.value + 1}`,
        { signal: controller.signal },
      )
      models.value = [
        ...new Map([...models.value, ...result.items].map((item) => [item.id, item])).values(),
      ]
      modelPage.value++
      modelTotal.value = result.total
    } else {
      const result = await request<Page<DatasetVersion>>(
        `${base}/datasets?page=${datasetPage.value + 1}`,
        { signal: controller.signal },
      )
      datasets.value = [
        ...new Map([...datasets.value, ...result.items].map((item) => [item.id, item])).values(),
      ]
      datasetPage.value++
      datasetTotal.value = result.total
    }
  } catch (cause) {
    if (!controller.signal.aborted) error.value = message(cause)
  } finally {
    loading.value = false
  }
}
async function checkEnvironment() {
  try {
    environment.value = await request<TrainingEnvironment>('/inference/environment', {
      signal: controller.signal,
    })
  } catch (cause) {
    if (!controller.signal.aborted) error.value = message(cause)
  }
}
async function submit() {
  if (busy.value || !valid.value) return
  busy.value = true
  error.value = ''
  try {
    emit(
      'created',
      await request<ValidationRun>(`${base}/validations`, {
        method: 'POST',
        body: JSON.stringify(form.value),
        signal: controller.signal,
      }),
    )
  } catch (cause) {
    if (!controller.signal.aborted) error.value = message(cause)
  } finally {
    busy.value = false
  }
}
onMounted(async () => {
  await checkEnvironment()
  await more('models')
  await more('datasets')
  if (form.value.model_id && !models.value.some((item) => item.id === form.value.model_id)) {
    try {
      models.value.unshift(
        await request<ModelVersion>(`${base}/models/${form.value.model_id}`, {
          signal: controller.signal,
        }),
      )
    } catch (cause) {
      if (!controller.signal.aborted) error.value = message(cause)
    }
  }
  if (!form.value.model_id) form.value.model_id = modelOptions.value[0]?.value ?? ''
  const model = models.value.find((item) => item.id === form.value.model_id)
  if (!form.value.dataset_id && model) form.value.dataset_id = model.dataset_id
  if (form.value.dataset_id && !datasets.value.some((item) => item.id === form.value.dataset_id)) {
    try {
      datasets.value.unshift(
        await request<DatasetVersion>(`${base}/datasets/${form.value.dataset_id}`, {
          signal: controller.signal,
        }),
      )
    } catch (cause) {
      if (!controller.signal.aborted) error.value = message(cause)
    }
  }
})
onUnmounted(() => controller.abort())
</script>

<template>
  <AppDialog title="创建模型验证" :busy="busy" @close="emit('close')">
    <div class="dialog-body training-form">
      <p class="muted">选择已训练模型，对固定版本的标注进行验证。关闭页面不影响验证任务。</p>
      <NAlert v-if="comparisonBase" type="info" :show-icon="false"
        >使用与“{{
          comparisonBase.name
        }}”相同的数据、阈值和输入尺寸。选择其他模型完成验证后，即可比较结果。</NAlert
      >
      <NAlert v-if="environment && !environment.installed" type="warning" :show-icon="false"
        >{{ environment.message }}
        <NButton size="tiny" @click="checkEnvironment">重新检查</NButton></NAlert
      >
      <label class="field"
        ><span>验证名称</span
        ><NInput
          v-model:value="form.name"
          :input-props="{ 'aria-label': '验证名称' }"
          placeholder="例如：V2 现场样本验证"
          :maxlength="80"
          :disabled="busy"
      /></label>
      <label class="field"
        ><span>模型版本</span
        ><NSelect
          v-model:value="form.model_id"
          aria-label="模型版本"
          filterable
          :options="modelOptions"
          :disabled="busy"
          placeholder="选择训练完成的模型"
      /></label>
      <NButton
        v-if="modelPage * 20 < modelTotal"
        size="tiny"
        :loading="loading"
        @click="more('models')"
        >加载更多模型</NButton
      >
      <p v-if="!loading && !models.length" class="muted">还没有可验证的模型，请先完成一次训练。</p>
      <label class="field"
        ><span>数据集版本</span
        ><NSelect
          v-model:value="form.dataset_id"
          aria-label="数据集版本"
          filterable
          :options="datasets.map((item) => ({ value: item.id, label: item.name }))"
          :disabled="busy || !!comparisonBase"
      /></label>
      <NButton
        v-if="datasetPage * 20 < datasetTotal"
        size="tiny"
        :loading="loading"
        @click="more('datasets')"
        >加载更多数据集</NButton
      >
      <div class="training-form-grid">
        <label class="field"
          ><span>验证范围</span
          ><NSelect
            v-model:value="form.split"
            aria-label="验证范围"
            :disabled="busy || !!comparisonBase"
            :options="[
              { value: 'val', label: '验证集 · 调参分析' },
              { value: 'test', label: '测试集 · 最终验收' },
            ]"
        /></label>
        <label class="field"
          ><span>运行设备</span
          ><NSelect
            v-model:value="form.device"
            aria-label="运行设备"
            :disabled="busy"
            :options="[
              { value: 'auto', label: '自动选择（优先 GPU）' },
              { value: 'cpu', label: 'CPU' },
              { value: '0', label: 'GPU 0' },
            ]"
        /></label>
        <label class="field"
          ><span>置信度阈值</span
          ><NInputNumber
            v-model:value="form.confidence"
            :input-props="{ 'aria-label': '置信度阈值' }"
            :min="0.001"
            :max="1"
            :step="0.05"
            :disabled="busy || !!comparisonBase"
            :update-value-on-input="false"
        /></label>
        <label class="field"
          ><span>匹配 IoU 阈值</span
          ><NInputNumber
            v-model:value="form.match_iou"
            :input-props="{ 'aria-label': '匹配 IoU 阈值' }"
            :min="0.01"
            :max="1"
            :step="0.05"
            :disabled="busy || !!comparisonBase"
            :update-value-on-input="false"
        /></label>
      </div>
      <p class="muted">
        置信度越高，保留的预测越少。类别相同且预测框与标注框的重叠程度达到 IoU 阈值，才算正确检测。
      </p>
      <label class="field"
        ><span>输入尺寸（32 的倍数）</span
        ><NInputNumber
          v-model:value="form.image_size"
          :input-props="{ 'aria-label': '输入尺寸' }"
          :min="64"
          :max="1280"
          :step="32"
          :precision="0"
          :disabled="busy || !!comparisonBase"
          :update-value-on-input="false"
      /></label>
      <p class="muted">
        本次共 {{ imageCount }} 张图片。验证集可用于调参；测试集建议仅在方案确定后用于验收。
      </p>
      <ModelInputSizeHint
        :training-size="modelTrainingSize"
        :current-size="form.image_size"
        :disabled="busy"
        :locked="!!comparisonBase"
        @apply="form.image_size = $event"
      />
      <NAlert v-if="selectedDataset && !imageCount" type="warning" :show-icon="false"
        >所选划分没有图片，请切换验证范围或数据集版本。</NAlert
      >
      <NAlert v-if="error" type="error" :show-icon="false" role="alert">{{ error }}</NAlert>
    </div>
    <footer class="dialog-footer">
      <NButton :disabled="busy" @click="emit('close')">取消</NButton
      ><NButton
        type="primary"
        :loading="busy"
        :disabled="busy || loading || !valid || !environment?.installed"
        @click="submit"
        >开始验证</NButton
      >
    </footer>
  </AppDialog>
</template>
