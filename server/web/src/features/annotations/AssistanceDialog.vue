<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import { NAlert, NButton, NCheckbox, NFormItem, NInputNumber, NSelect } from 'naive-ui'
import AppDialog from '../../components/AppDialog.vue'
import { message, request } from '../../lib/http'
import {
  categoryLabel,
  imageUrl,
  projectPath,
  type Category,
  type DataImage,
  type Page,
} from '../projects/api'
import type { ModelVersion } from '../training/api'
import ModelInputSizeHint from '../training/ModelInputSizeHint.vue'
import { inputSizeOptions } from '../training/modelInputSize'
import AnnotationCanvas from './AnnotationCanvas.vue'
import { annotationPath, cloneDraft, type AnnotationDocument, type Box } from './api'

const props = defineProps<{
  projectId: string
  image: DataImage
  categories: Category[]
  revision: number
  existing: Box[]
  modelId: string
}>()
const emit = defineEmits<{ close: []; adopt: [boxes: Box[], modelId: string] }>()
type Candidate = Box & { confidence: number }
interface Suggestions {
  image_id: string
  model_id: string
  revision: number
  width: number
  height: number
  candidates: Candidate[]
  skipped: number
  limit_reached: boolean
  untrained_category_ids: string[]
}
const model = ref(props.modelId),
  confidence = ref(0.25),
  imageSize = ref(640),
  device = ref('auto')
const models = ref<ModelVersion[]>([]),
  modelPage = ref(0),
  total = ref(0),
  loading = ref(false)
const generating = ref(false),
  applying = ref(false),
  error = ref(''),
  modelError = ref('')
const result = ref<Suggestions>(),
  selected = ref<string[]>([])
const chosen = computed(
  () => result.value?.candidates.filter((box) => selected.value.includes(box.id)) ?? [],
)
const preview = computed(() => props.existing.concat(chosen.value))
const options = computed(() => models.value.map((item) => ({ label: item.name, value: item.id })))
const modelTrainingSize = computed(
  () => models.value.find((item) => item.id === model.value)?.image_size,
)
const untrained = computed(() =>
  props.categories
    .filter((c) => result.value?.untrained_category_ids.includes(c.id))
    .map(categoryLabel)
    .join('、'),
)
const controller = new AbortController()
let operation: AbortController | undefined,
  generation = 0
function discard() {
  generation++
  operation?.abort()
  generating.value = false
  result.value = undefined
  selected.value = []
  error.value = ''
}
watch([model, confidence, imageSize, device], discard)
async function loadModels() {
  if (loading.value) return
  loading.value = true
  modelError.value = ''
  try {
    const response = await request<Page<ModelVersion>>(
      `${projectPath(props.projectId)}/models?page=${modelPage.value + 1}`,
      { signal: controller.signal },
    )
    if (controller.signal.aborted) return
    models.value.push(...response.items)
    total.value = response.total
    modelPage.value++
    if (!model.value) model.value = response.items[0]?.id ?? ''
  } catch (cause) {
    if (!controller.signal.aborted) modelError.value = message(cause)
  } finally {
    loading.value = false
  }
}
function valid(value: Suggestions) {
  return (
    value.image_id === props.image.id &&
    value.model_id === model.value &&
    value.revision === props.revision &&
    value.width === props.image.width &&
    value.height === props.image.height &&
    Array.isArray(value.candidates) &&
    value.candidates.length <= 1000 &&
    Array.isArray(value.untrained_category_ids) &&
    typeof value.limit_reached === 'boolean' &&
    Number.isInteger(value.skipped) &&
    value.skipped >= 0 &&
    new Set(value.candidates.map((b) => b.id)).size === value.candidates.length &&
    value.candidates.every(
      (box) =>
        typeof box.id === 'string' &&
        /^[0-9a-f-]{32,36}$/i.test(box.id) &&
        box.kind === 'bbox' &&
        props.categories.some((c) => c.id === box.category_id.replaceAll('-', '')) &&
        [box.x, box.y, box.width, box.height, box.confidence].every(Number.isFinite) &&
        box.x >= 0 &&
        box.y >= 0 &&
        box.width > 0 &&
        box.height > 0 &&
        box.x + box.width <= 1.000000001 &&
        box.y + box.height <= 1.000000001 &&
        box.confidence >= 0 &&
        box.confidence <= 1,
    )
  )
}
async function generate() {
  if (!model.value || generating.value || applying.value) return
  discard()
  const run = generation
  const current = new AbortController()
  operation = current
  generating.value = true
  try {
    const value = await request<Suggestions>(
      `${annotationPath(props.projectId, props.image.id)}/suggestions`,
      {
        method: 'POST',
        signal: current.signal,
        timeoutMs: 65000,
        body: JSON.stringify({
          model_id: model.value,
          revision: props.revision,
          confidence: confidence.value,
          image_size: imageSize.value,
          device: device.value,
        }),
      },
    )
    if (run !== generation || current.signal.aborted) return
    if (!valid(value)) throw new Error('候选框与当前图片、类别或标注版本不匹配，请重新生成。')
    value.candidates = value.candidates.map((box) => ({
      ...box,
      id: box.id.replaceAll('-', ''),
      category_id: box.category_id.replaceAll('-', ''),
    }))
    result.value = value
    selected.value = value.candidates.map((box) => box.id)
  } catch (cause) {
    if (run === generation && !current.signal.aborted) error.value = message(cause)
  } finally {
    if (run === generation) generating.value = false
  }
}
async function adopt() {
  if (!result.value || !chosen.value.length || applying.value) return
  if (props.existing.length + chosen.value.length > 2000) {
    error.value = '采纳后超过每张 2000 个目标上限，请减少勾选。'
    return
  }
  applying.value = true
  error.value = ''
  const boxes = cloneDraft({ state: 'completed', objects: chosen.value }).objects
  try {
    const saved = await request<AnnotationDocument>(
      annotationPath(props.projectId, props.image.id),
      { signal: controller.signal, cache: 'no-store' },
    )
    if (controller.signal.aborted) return
    if (saved.revision !== props.revision)
      throw new Error('标注已在其他页面更新，请关闭辅助标注并重新载入，已有标注未改变。')
    emit('adopt', boxes, model.value)
  } catch (cause) {
    if (!controller.signal.aborted) error.value = message(cause)
  } finally {
    applying.value = false
  }
}
void loadModels()
onUnmounted(() => {
  discard()
  controller.abort()
})
</script>

<template>
  <AppDialog title="模型辅助标注" wide :busy="applying" @close="emit('close')">
    <div class="dialog-body assistance-body">
      <NAlert type="info" :show-icon="false"
        >为当前图片生成候选框，勾选采纳后自动保存为已标注。已有人工标注保留，请检查误框、漏框和类别。</NAlert
      >
      <div class="assistance-options">
        <NFormItem label="项目模型"
          ><NSelect
            v-model:value="model"
            :options="options"
            :loading="loading"
            :disabled="generating || applying"
            placeholder="选择本项目已训练的模型"
            aria-label="辅助标注模型"
        /></NFormItem>
        <NFormItem label="置信度"
          ><NInputNumber
            v-model:value="confidence"
            :min="0.001"
            :max="1"
            :step="0.05"
            :precision="3"
            :disabled="generating || applying"
            :input-props="{ 'aria-label': '辅助标注置信度' }"
        /></NFormItem>
        <NFormItem label="输入尺寸"
          ><NSelect
            v-model:value="imageSize"
            :options="inputSizeOptions(modelTrainingSize)"
            :disabled="generating || applying"
            aria-label="辅助标注输入尺寸"
        /></NFormItem>
        <NFormItem label="设备"
          ><NSelect
            v-model:value="device"
            :options="[
              { label: '自动选择', value: 'auto' },
              { label: 'CPU', value: 'cpu' },
              { label: 'GPU 0', value: '0' },
            ]"
            :disabled="generating || applying"
            aria-label="辅助标注设备"
        /></NFormItem>
      </div>
      <NAlert v-if="modelError" type="error" :show-icon="false"
        >{{ modelError }} <NButton size="small" @click="loadModels">重试读取模型</NButton></NAlert
      >
      <ModelInputSizeHint
        :training-size="modelTrainingSize"
        :current-size="imageSize"
        :disabled="generating || applying"
        @apply="imageSize = $event"
      />
      <NButton
        v-if="models.length < total"
        size="small"
        :disabled="loading || applying"
        @click="loadModels"
        >加载更多模型</NButton
      >
      <p v-if="!loading && !models.length && !modelError" class="section-note">
        本项目还没有已完成的模型。请先人工标注首批数据、创建数据集版本并训练模型。
      </p>
      <div class="assistance-actions">
        <NButton
          type="primary"
          :disabled="!model || confidence == null || generating || applying"
          @click="generate"
          >{{ generating ? '正在生成…' : '生成候选框' }}</NButton
        >
        <NButton v-if="generating" @click="discard">取消生成</NButton>
        <span class="section-note">只处理当前图片；推理资源忙时可稍后重试。</span>
      </div>
      <NAlert v-if="error" type="error" :show-icon="false" role="alert">{{ error }}</NAlert>
      <template v-if="result">
        <NAlert v-if="result.limit_reached || untrained" type="warning" :show-icon="false"
          >{{ result.limit_reached ? '预测达到数量上限，候选结果可能不完整。' : ''
          }}{{ untrained ? `此模型未训练以下类别，请人工补标：${untrained}。` : '' }}</NAlert
        >
        <p class="section-note">
          已有 {{ existing.length }} 个标注保留；生成
          {{ result.candidates.length }} 个候选框，已过滤
          {{ result.skipped }} 个同类别高度重叠框（IoU ≥ 0.8）。无候选框不等于图片无目标。
        </p>
        <div class="assistance-preview">
          <AnnotationCanvas
            :src="imageUrl(projectId, image.id, 'original')"
            :width="image.width"
            :height="image.height"
            :boxes="preview"
            :categories="categories"
            category=""
            selected=""
            readonly
          />
          <div class="candidate-list">
            <strong>勾选需要采纳的候选框</strong>
            <div class="assistance-actions">
              <NButton
                size="tiny"
                :disabled="applying"
                @click="selected = result.candidates.map((b) => b.id)"
                >全选</NButton
              ><NButton size="tiny" :disabled="applying" @click="selected = []">全不选</NButton>
            </div>
            <label v-for="(box, index) in result.candidates" :key="box.id"
              ><NCheckbox
                :checked="selected.includes(box.id)"
                :disabled="applying"
                :aria-label="`采纳候选框 ${index + 1}`"
                @update:checked="
                  (checked) =>
                    (selected = checked
                      ? [...selected, box.id]
                      : selected.filter((id) => id !== box.id))
                "
              />{{ index + 1 }} ·
              {{
                categories.find((c) => c.id === box.category_id)?.description ||
                categories.find((c) => c.id === box.category_id)?.name
              }}
              · {{ (box.confidence * 100).toFixed(0) }}%</label
            >
            <p v-if="!result.candidates.length" class="section-note">
              没有可新增的候选框。可调整阈值或继续人工标注。
            </p>
          </div>
        </div>
        <p class="section-note">
          预览包含已有标注及勾选的候选框。采纳后可在工作台移动、缩放、改类别或删除，并可撤销整次采纳。
        </p>
      </template>
    </div>
    <footer class="dialog-footer">
      <NButton :disabled="applying" @click="emit('close')">关闭</NButton
      ><NButton
        type="primary"
        :disabled="
          !chosen.length || generating || applying || existing.length + chosen.length > 2000
        "
        :loading="applying"
        @click="adopt"
        >采纳选中框（{{ chosen.length }}）</NButton
      >
    </footer>
  </AppDialog>
</template>

<style scoped>
.assistance-body {
  display: grid;
  gap: 12px;
  max-height: calc(100vh - 210px);
  overflow: auto;
}
.assistance-options {
  display: grid;
  grid-template-columns: 2fr 1fr 1fr 1fr;
  gap: 12px;
}
.assistance-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}
.assistance-preview {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 240px;
  height: 380px;
  gap: 12px;
}
.candidate-list {
  overflow: auto;
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 12px;
  border: 1px solid var(--border);
  border-radius: 8px;
  font-size: 12px;
}
.candidate-list label {
  display: flex;
  align-items: center;
  gap: 8px;
}
</style>
