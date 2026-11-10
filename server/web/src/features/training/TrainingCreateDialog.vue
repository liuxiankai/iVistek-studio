<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { NAlert, NButton, NInput, NInputNumber, NSelect, NSwitch } from 'naive-ui'
import AppDialog from '../../components/AppDialog.vue'
import { message, request } from '../../lib/http'
import { projectPath, type Page } from '../projects/api'
import type { DatasetVersion } from '../datasets/api'
import type { ModelVersion, TrainingEnvironment, TrainingOptions, TrainingTask } from './api'

const props = defineProps<{ projectId: string; datasetId?: string; retry?: TrainingTask | null }>()
const emit = defineEmits<{ close: []; created: [value: TrainingTask] }>()
const form = ref<TrainingOptions>(
  props.retry
    ? {
        ...props.retry.options,
        workers: props.retry.options.workers ?? 2,
        amp: props.retry.options.amp ?? true,
        image_cache: props.retry.options.image_cache ?? 'auto',
        name: `${props.retry.name.slice(0, 70)} 重试`,
        request_id: crypto.randomUUID(),
      }
    : {
        request_id: crypto.randomUUID(),
        dataset_id: props.datasetId ?? '',
        name: '',
        base_model_id: null,
        preset: 'yolo26n.pt',
        epochs: 100,
        image_size: 640,
        batch: 8,
        device: 'auto',
        seed: 42,
        workers: 2,
        amp: true,
        image_cache: 'auto',
      },
)
const source = ref(form.value.base_model_id ?? form.value.preset)
const versions = ref<DatasetVersion[]>([]),
  models = ref<ModelVersion[]>([])
const versionPage = ref(0),
  modelPage = ref(0),
  versionTotal = ref(0),
  modelTotal = ref(0)
const environment = ref<TrainingEnvironment | null>(null),
  busy = ref(false),
  loading = ref(true),
  error = ref('')
const controller = new AbortController()
const base = projectPath(props.projectId)
const versionOptions = computed(() =>
  versions.value.map((item) => ({
    value: item.id,
    label: `${item.name} · ${item.report.total} 张图片`,
  })),
)
const sourceOptions = computed(() => [
  {
    type: 'group' as const,
    key: 'presets',
    label: '预训练模型',
    children: [
      { value: 'yolo26n.pt', label: 'YOLO26n · 轻量' },
      { value: 'yolo26s.pt', label: 'YOLO26s · 小型' },
      { value: 'yolo26m.pt', label: 'YOLO26m · 中型' },
      ...(props.retry?.options.preset.startsWith('yolo11')
        ? [
            {
              value: props.retry.options.preset,
              label: `${props.retry.options.preset} · 原任务模型`,
            },
          ]
        : []),
    ],
  },
  {
    type: 'group' as const,
    key: 'models',
    label: '本项目模型版本',
    children: models.value.map((item) => ({ value: item.id, label: item.name })),
  },
])
const devices = [
  { value: 'auto', label: '自动选择（优先 GPU）' },
  { value: 'cpu', label: 'CPU' },
  { value: '0', label: 'GPU 0' },
]
const valid = computed(
  () =>
    form.value.name.trim() &&
    form.value.dataset_id &&
    form.value.image_size >= 64 &&
    form.value.image_size % 32 === 0 &&
    form.value.epochs >= 1 &&
    form.value.batch >= 1 &&
    Number.isInteger(form.value.workers) &&
    (form.value.workers ?? -1) >= 0 &&
    (form.value.workers ?? 9) <= 8,
)
watch(
  () => [
    form.value.name,
    form.value.dataset_id,
    source.value,
    form.value.epochs,
    form.value.image_size,
    form.value.batch,
    form.value.device,
    form.value.seed,
    form.value.workers,
    form.value.amp,
    form.value.image_cache,
  ],
  () => {
    form.value.request_id = crypto.randomUUID()
  },
)
async function more(kind: 'datasets' | 'models') {
  try {
    if (kind === 'datasets') {
      const result = await request<Page<DatasetVersion>>(
        `${base}/datasets?page=${versionPage.value + 1}`,
        { signal: controller.signal },
      )
      const byId = new Map([...versions.value, ...result.items].map((item) => [item.id, item]))
      versions.value = [...byId.values()]
      versionPage.value++
      versionTotal.value = result.total
    } else {
      const result = await request<Page<ModelVersion>>(
        `${base}/models?page=${modelPage.value + 1}`,
        { signal: controller.signal },
      )
      models.value.push(...result.items)
      modelPage.value++
      modelTotal.value = result.total
    }
  } catch (cause) {
    if (!controller.signal.aborted) error.value = message(cause)
  }
}
async function initialize() {
  loading.value = true
  error.value = ''
  versions.value = []
  models.value = []
  versionPage.value = 0
  modelPage.value = 0
  await Promise.all([more('datasets'), more('models')])
  try {
    environment.value = await request<TrainingEnvironment>('/training/environment', {
      signal: controller.signal,
    })
    if (
      form.value.dataset_id &&
      !versions.value.some((item) => item.id === form.value.dataset_id)
    ) {
      versions.value.unshift(
        await request<DatasetVersion>(`${base}/datasets/${form.value.dataset_id}`, {
          signal: controller.signal,
        }),
      )
    }
  } catch (cause) {
    if (!controller.signal.aborted) error.value = message(cause)
  } finally {
    loading.value = false
  }
}
async function submit() {
  if (busy.value || !valid.value) return
  busy.value = true
  error.value = ''
  const preset = source.value.endsWith('.pt') ? source.value : ''
  try {
    const task = await request<TrainingTask>(`${base}/training`, {
      method: 'POST',
      body: JSON.stringify({ ...form.value, preset, base_model_id: preset ? null : source.value }),
      signal: controller.signal,
    })
    emit('created', task)
  } catch (cause) {
    if (!controller.signal.aborted) error.value = message(cause)
  } finally {
    busy.value = false
  }
}
onMounted(initialize)
onUnmounted(() => controller.abort())
</script>
<template>
  <AppDialog :title="retry ? '重新创建训练' : '创建训练任务'" :busy="busy" @close="emit('close')">
    <div class="dialog-body training-form">
      <NAlert type="info" :show-icon="false"
        >使用固定的数据集版本训练。关闭页面不会停止任务；重试会创建新任务，保留原记录。</NAlert
      >
      <NAlert v-if="environment && !environment.installed" type="warning" :show-icon="false"
        >{{ environment.message
        }}<NButton size="tiny" @click="initialize">重新检查</NButton></NAlert
      >
      <label class="field"
        ><span>任务名称</span
        ><NInput
          v-model:value="form.name"
          :input-props="{ 'aria-label': '任务名称' }"
          placeholder="例如：V1 阀体检测基线"
          :maxlength="80"
          :disabled="busy"
      /></label>
      <label class="field"
        ><span>数据集版本</span
        ><NSelect
          v-model:value="form.dataset_id"
          aria-label="数据集版本"
          filterable
          :options="versionOptions"
          placeholder="选择已固定的数据集"
          :disabled="busy"
      /></label>
      <NButton v-if="versionPage * 20 < versionTotal" size="tiny" @click="more('datasets')"
        >加载更多数据集版本</NButton
      >
      <label class="field"
        ><span>初始模型</span
        ><NSelect
          v-model:value="source"
          aria-label="初始模型"
          :options="sourceOptions"
          :disabled="busy"
      /></label>
      <NButton v-if="models.length < modelTotal" size="tiny" @click="more('models')"
        >加载更多模型版本</NButton
      >
      <p class="muted">
        首次使用预训练模型需要训练端联网下载权重。使用已有模型会进行新一轮微调，不是接着上次轮次续跑。
      </p>
      <div class="training-form-grid">
        <label class="field"
          ><span>训练轮数</span
          ><NInputNumber
            v-model:value="form.epochs"
            :input-props="{ 'aria-label': '训练轮数' }"
            :min="1"
            :max="1000"
            :precision="0"
            :disabled="busy"
            :update-value-on-input="false"
        /></label>
        <label class="field"
          ><span>输入尺寸（32 的倍数）</span
          ><NInputNumber
            v-model:value="form.image_size"
            :input-props="{ 'aria-label': '输入尺寸' }"
            :min="64"
            :max="1280"
            :step="32"
            :precision="0"
            :disabled="busy"
            :update-value-on-input="false"
        /></label>
        <label class="field"
          ><span>每批图片数</span
          ><NInputNumber
            v-model:value="form.batch"
            :input-props="{ 'aria-label': '每批图片数' }"
            :min="1"
            :max="64"
            :precision="0"
            :disabled="busy"
            :update-value-on-input="false"
        /></label>
        <label class="field"
          ><span>运行设备</span
          ><NSelect
            v-model:value="form.device"
            aria-label="运行设备"
            :options="devices"
            :disabled="busy"
        /></label>
      </div>
      <p class="muted">
        默认一次执行一个训练任务。显存不足时，可减小每批图片数或输入尺寸。随机种子：{{
          form.seed
        }}。
      </p>
      <details>
        <summary>训练性能设置</summary>
        <div class="training-form-grid">
          <label class="field"
            ><span>数据加载进程</span
            ><NInputNumber
              v-model:value="form.workers"
              :min="0"
              :max="8"
              :precision="0"
              :disabled="busy"
              :update-value-on-input="false"
              :input-props="{ 'aria-label': '数据加载进程' }"
          /></label>
          <label class="field"
            ><span>图片缓存</span
            ><NSelect
              v-model:value="form.image_cache"
              :disabled="busy"
              aria-label="图片缓存"
              :options="[
                { value: 'auto', label: '自动（内存充足时启用）' },
                { value: 'off', label: '关闭' },
              ]"
          /></label>
          <label class="field"
            ><span>混合精度</span
            ><NSwitch v-model:value="form.amp" :disabled="busy" aria-label="混合精度"
          /></label>
        </div>
        <p class="muted">
          默认使用 2 个加载进程。0 表示主进程加载；CPU 训练自动使用
          0。混合精度通过设备检查后启用，内存缓存会预留系统及加载进程所需空间；实际设置见训练日志。
        </p>
      </details>
      <NAlert v-if="error" type="error" :show-icon="false" role="alert">{{ error }}</NAlert>
    </div>
    <footer class="dialog-footer">
      <NButton :disabled="busy" @click="emit('close')">取消</NButton
      ><NButton
        type="primary"
        :loading="busy"
        :disabled="busy || loading || !valid || !environment?.installed"
        @click="submit"
        >提交训练</NButton
      >
    </footer>
  </AppDialog>
</template>
