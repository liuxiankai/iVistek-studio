<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { NAlert, NButton, NCheckbox, NInput, NInputNumber, NSelect, NSwitch } from 'naive-ui'
import { Check, Database, SlidersHorizontal } from '@lucide/vue'
import AppDialog from '../../components/AppDialog.vue'
import { message, request } from '../../lib/http'
import { projectPath, type Page } from '../projects/api'
import { splitLabels, type DatasetVersion } from '../datasets/api'
import type { ValidationRun } from '../validation/api'
import type { ModelVersion, TrainingEnvironment, TrainingOptions, TrainingTask } from './api'

const props = defineProps<{ projectId: string; datasetId?: string; retry?: TrainingTask | null }>()
const emit = defineEmits<{ close: []; created: [value: TrainingTask] }>()
const form = ref<TrainingOptions>(
  props.retry
    ? {
        ...props.retry.options,
        dataset_id: props.retry.dataset_id,
        base_model_id: props.retry.base_model_id,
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
const selectedVersion = computed(() =>
  versions.value.find((item) => item.id === form.value.dataset_id),
)
const missingTraining = computed(
  () => selectedVersion.value?.report.categories?.filter((item) => item.train === 0) ?? [],
)
const missingValidation = computed(
  () =>
    selectedVersion.value?.report.categories?.filter((item) => item.train > 0 && item.val === 0) ??
    [],
)
const sparseTraining = computed(
  () =>
    selectedVersion.value?.report.categories?.filter((item) => item.train > 0 && item.train < 20) ??
    [],
)
const missingAcknowledged = ref(false)
watch(
  () => form.value.dataset_id,
  () => {
    missingAcknowledged.value = false
  },
)
const presets = [
  { value: 'yolo26n.pt', label: 'YOLO26n', size: '轻量' },
  { value: 'yolo26s.pt', label: 'YOLO26s', size: '小型' },
  { value: 'yolo26m.pt', label: 'YOLO26m', size: '中型' },
]
if (props.retry?.options.preset.startsWith('yolo11'))
  presets.push({
    value: props.retry.options.preset,
    label: props.retry.options.preset.slice(0, -3),
    size: '原任务',
  })
const referenceId = ref<string | null>(null)
const knownNames = ref<Record<string, string>>({})
const origin = ref<ValidationRun | null>(null)
const originError = ref(''),
  originLoading = ref(false),
  referenceError = ref(''),
  referenceTask = ref<TrainingTask | null>(null)
const reloadReference = ref(0)
const modelOptions = computed(() => {
  const entries = new Map(models.value.map((item) => [item.id, item.name]))
  for (const [id, name] of Object.entries(knownNames.value)) entries.set(id, name)
  return [...entries].map(([value, label]) => ({ value, label }))
})
const weightLabel = computed(
  () =>
    presets.find((item) => item.value === source.value)?.label ??
    modelOptions.value.find((item) => item.value === source.value)?.label ??
    '项目模型权重',
)
watch(
  () => selectedVersion.value?.source_validation_id,
  async (id, _, cleanup) => {
    const active = new AbortController()
    cleanup(() => active.abort())
    origin.value = null
    originError.value = ''
    originLoading.value = !!id
    referenceId.value = props.retry?.base_model_id ?? null
    if (!id) return
    try {
      const run = await request<ValidationRun>(`${base}/validations/${encodeURIComponent(id)}`, {
        signal: active.signal,
      })
      if (active.signal.aborted) return
      origin.value = run
      knownNames.value[run.model_id] = run.context.model_name
      referenceId.value = run.model_id
    } catch (cause) {
      if (!active.signal.aborted) originError.value = message(cause)
    } finally {
      if (!active.signal.aborted) originLoading.value = false
    }
  },
  { immediate: true },
)
watch(
  [referenceId, reloadReference],
  async ([id], _, cleanup) => {
    const active = new AbortController()
    cleanup(() => active.abort())
    referenceTask.value = null
    referenceError.value = ''
    if (!id) return
    try {
      const task = await request<TrainingTask>(`${base}/training/${encodeURIComponent(id)}`, {
        signal: active.signal,
      })
      if (!active.signal.aborted && task.id === id) {
        referenceTask.value = task
        knownNames.value[id] = task.name
      }
    } catch (cause) {
      if (!active.signal.aborted) referenceError.value = message(cause)
    }
  },
  { immediate: true },
)
function recipe(options: TrainingOptions) {
  return {
    epochs: options.epochs,
    image_size: options.image_size,
    batch: options.batch,
    device: options.device,
    seed: options.seed,
    workers: options.workers ?? 2,
    amp: options.amp ?? true,
    image_cache: options.image_cache ?? 'auto',
  }
}
function copyParameters() {
  if (referenceTask.value) Object.assign(form.value, recipe(referenceTask.value.options))
}
const parameterLabels = {
  epochs: '训练轮数',
  image_size: '输入尺寸',
  batch: '每批图片数',
  device: '运行设备',
  seed: '随机种子',
  workers: '数据加载进程',
  amp: '混合精度',
  image_cache: '图片缓存',
}
const differences = computed(() => {
  if (!referenceTask.value) return []
  const previous = recipe(referenceTask.value.options),
    current = recipe(form.value)
  return (Object.keys(previous) as (keyof typeof previous)[])
    .filter((key) => previous[key] !== current[key])
    .map((key) => parameterLabels[key])
})
const devices = computed(() => [
  { value: 'auto', label: '自动选择（优先 GPU）' },
  { value: 'cpu', label: 'CPU' },
  { value: '0', label: 'GPU 0' },
  ...(!['auto', 'cpu', '0'].includes(form.value.device)
    ? [{ value: form.value.device, label: `GPU ${form.value.device}` }]
    : []),
])
const valid = computed(
  () =>
    form.value.name.trim() &&
    selectedVersion.value &&
    (!missingTraining.value.length || missingAcknowledged.value) &&
    form.value.image_size >= 64 &&
    form.value.image_size % 32 === 0 &&
    form.value.epochs >= 1 &&
    form.value.batch >= 1 &&
    Number.isInteger(form.value.seed) &&
    form.value.seed >= 0 &&
    form.value.seed <= 2147483647 &&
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
  if (busy.value || loading.value || !environment.value?.installed || !valid.value) return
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
  <AppDialog
    wide
    :title="retry ? '重新创建训练' : '创建训练任务'"
    :busy="busy"
    @close="emit('close')"
  >
    <div class="training-layout">
      <section class="training-form" aria-label="训练配置">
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

        <section class="weights">
          <header>
            <h3>起始权重</h3>
            <small>目标检测</small>
          </header>
          <div class="preset-grid" aria-label="预训练权重">
            <button
              v-for="preset in presets"
              :key="preset.value"
              type="button"
              :aria-pressed="source === preset.value"
              :disabled="busy"
              @click="source = preset.value"
            >
              <strong>{{ preset.label }}</strong
              ><span>{{ preset.size }}</span
              ><Check v-if="source === preset.value" :size="14" />
            </button>
          </div>
          <div v-if="originLoading" role="status" class="muted">正在读取复核来源…</div>
          <NAlert v-if="originError" type="warning" :show-icon="false"
            >来源验证读取失败 · {{ originError }}</NAlert
          >
          <div v-if="modelOptions.length || origin || retry?.base_model_id" class="reference">
            <label class="field"
              ><span>参考项目模型</span>
              <NSelect
                v-model:value="referenceId"
                aria-label="参考项目模型"
                :options="modelOptions"
                filterable
                clearable
                placeholder="选择已有模型"
                :disabled="busy || originLoading"
              />
            </label>
            <NButton v-if="modelPage * 20 < modelTotal" size="tiny" @click="more('models')"
              >加载更多项目模型</NButton
            >
            <small v-if="origin"
              >来源验证 · {{ origin.name }}（{{ origin.context.model_name }}）</small
            >
            <div v-if="referenceId" class="reference-actions">
              <NButton size="small" :disabled="busy || !referenceTask" @click="copyParameters"
                >沿用训练参数</NButton
              >
              <NButton
                size="small"
                :disabled="busy || source === referenceId"
                @click="source = referenceId"
                >{{ source === referenceId ? '已选用该权重' : '使用该权重微调' }}</NButton
              >
            </div>
            <NAlert v-if="referenceError" type="warning" :show-icon="false"
              >训练参数读取失败 · {{ referenceError }}
              <NButton size="tiny" @click="reloadReference++">重试读取参数</NButton></NAlert
            >
          </div>
        </section>
        <details class="recipe">
          <summary>
            <SlidersHorizontal :size="15" />训练参数
            <span>{{ form.epochs }} 轮 · {{ form.image_size }} px · 每批 {{ form.batch }} 张</span>
          </summary>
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
          </div>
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

          <label class="field"
            ><span>随机种子</span
            ><NInputNumber
              v-model:value="form.seed"
              :min="0"
              :max="2147483647"
              :precision="0"
              :disabled="busy"
              :input-props="{ 'aria-label': '随机种子' }"
          /></label>
        </details>
        <NAlert
          v-if="missingTraining.length"
          type="warning"
          :show-icon="false"
          title="部分类别没有训练样本"
        >
          <p>以下类别无法从本次数据中学习识别，增加训练轮数也不能弥补：</p>
          <ul>
            <li v-for="item in missingTraining" :key="item.id">
              {{ item.name }}{{ item.description ? ` · ${item.description}` : '' }}
            </li>
          </ul>
          <p>如果这些类别需要检测，请先补标或调整数据划分，再创建新版本。</p>
          <NCheckbox v-model:checked="missingAcknowledged" :disabled="busy"
            >本次暂不要求识别这些类别，继续训练</NCheckbox
          >
        </NAlert>
        <NAlert
          v-if="missingValidation.length || sparseTraining.length"
          type="info"
          :show-icon="false"
          title="样本覆盖提醒"
        >
          <p v-if="sparseTraining.length">
            训练目标少于 20 个：{{
              sparseTraining.map((item) => `${item.name}（${item.train} 个）`).join('、')
            }}。这是补样本提示，不是效果合格标准；优先增加不同视频或工件的样本。
          </p>
          <p v-if="missingValidation.length">
            验证集未覆盖：{{
              missingValidation.map((item) => item.name).join('、')
            }}。整体分数不能代表这些类别的效果。
          </p>
        </NAlert>
      </section>
      <aside aria-label="本次训练摘要" class="training-summary">
        <h3><Database :size="17" />本次训练</h3>
        <div class="version-name">
          <small>冻结的数据集版本</small><strong>{{ selectedVersion?.name ?? '待选择' }}</strong>
        </div>
        <div v-if="selectedVersion?.report.splits" class="split-counts">
          <span v-for="(label, key) in splitLabels" :key="key"
            >{{ label }}<b>{{ selectedVersion.report.splits[key].toLocaleString() }}</b></span
          >
        </div>
        <dl>
          <div>
            <dt>起始权重</dt>
            <dd>{{ weightLabel }}</dd>
          </div>
          <div>
            <dt>训练方式</dt>
            <dd>{{ source.endsWith('.pt') ? '从预训练权重开始' : '项目模型微调' }}</dd>
          </div>
          <div>
            <dt>轮数 / 输入尺寸</dt>
            <dd>{{ form.epochs }} 轮 / {{ form.image_size }} px</dd>
          </div>
        </dl>
        <p v-if="referenceTask" class="recipe-diff" aria-live="polite">
          {{
            differences.length
              ? '与参考模型不同的参数：' + differences.join('、')
              : '训练参数与参考模型一致'
          }}
        </p>
        <label class="field"
          ><span>运行设备</span
          ><NSelect
            v-model:value="form.device"
            aria-label="运行设备"
            :options="devices"
            :disabled="busy"
        /></label>
        <NAlert v-if="environment && !environment.installed" type="warning" :show-icon="false"
          >{{ environment.message
          }}<NButton size="tiny" @click="initialize">重新检查</NButton></NAlert
        >

        <NAlert v-if="error" type="error" :show-icon="false" role="alert">{{ error }}</NAlert>
        <NButton
          type="primary"
          block
          :loading="busy"
          :disabled="busy || loading || !valid || !environment?.installed"
          @click="submit"
          >开始训练</NButton
        >
        <NButton text :disabled="busy" @click="emit('close')">取消</NButton>
        <p v-if="!source.endsWith('.pt')" class="muted">使用所选权重开始新一轮微调。</p>
      </aside>
    </div>
  </AppDialog>
</template>
<style scoped>
.training-layout {
  display: grid;
  grid-template-columns: minmax(0, 1.65fr) minmax(255px, 1fr);
  max-height: calc(100dvh - 155px);
  overflow: auto;
  align-items: start;
}
.training-form {
  padding: 20px 24px 26px;
  gap: 18px;
}
.training-summary {
  position: sticky;
  top: 0;
  background: var(--surface-soft);
  border-left: 1px solid var(--border);
  padding: 22px;
  display: grid;
  gap: 15px;
  align-self: start;
}
.training-summary h3,
.weights header,
.reference-actions,
summary {
  display: flex;
  align-items: center;
  gap: 8px;
}
.training-summary h3,
.weights h3,
.training-form p,
.training-summary p {
  margin: 0;
}
.training-summary small,
.weights small,
.preset-grid span,
dt,
summary span,
.recipe-diff {
  color: var(--muted);
  font-size: 12px;
}
.version-name {
  display: grid;
  gap: 3px;
}
.version-name strong {
  font-size: 17px;
  overflow-wrap: anywhere;
}
.split-counts {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 8px;
}
.split-counts span {
  display: grid;
  gap: 2px;
  color: var(--muted);
  font-size: 12px;
}
.split-counts b {
  font-size: 19px;
  color: var(--text);
  font-variant-numeric: tabular-nums;
}
dl {
  margin: 0;
  padding: 14px 0;
  border-block: 1px solid var(--border);
  display: grid;
  gap: 9px;
}
dl div {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  gap: 8px;
}
dd {
  margin: 0;
  text-align: right;
  overflow-wrap: anywhere;
}
.weights,
.reference,
.training-summary .field {
  display: grid;
  gap: 8px;
}
.weights {
  gap: 12px;
}
.weights header {
  justify-content: space-between;
}
.preset-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 8px;
}
.preset-grid button {
  font: inherit;
  position: relative;
  text-align: left;
  display: grid;
  gap: 2px;
  padding: 10px;
  border: 1px solid var(--border);
  border-radius: 8px;
  color: var(--text);
  background: var(--surface);
  cursor: pointer;
}
.preset-grid button[aria-pressed='true'] {
  border-color: var(--accent);
  background: var(--accent-soft);
}
.preset-grid button svg {
  position: absolute;
  right: 7px;
  bottom: 10px;
  color: var(--accent);
}
.reference {
  padding-top: 4px;
}
.recipe {
  border-top: 1px solid var(--border);
  padding-top: 12px;
}
.recipe summary {
  cursor: pointer;
  font-weight: 600;
  list-style: none;
}
summary span {
  margin-left: auto;
  font-weight: 400;
}
.recipe summary::after {
  content: '▾';
  color: var(--muted);
}
.recipe[open] summary::after {
  transform: rotate(180deg);
}
.recipe .training-form-grid,
.recipe > .field {
  margin-top: 12px;
}
.recipe-diff {
  line-height: 1.5;
}
</style>
