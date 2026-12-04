<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import {
  NAlert,
  NButton,
  NCheckbox,
  NForm,
  NFormItem,
  NInput,
  NInputNumber,
  NSelect,
} from 'naive-ui'
import AppDialog from '../../components/AppDialog.vue'
import { message, request } from '../../lib/http'
import { projectPath, type ImportBatch } from '../projects/api'
import DatasetReportView from './DatasetReport.vue'
import ReviewChanges from './ReviewChanges.vue'
import type { ValidationRun } from '../validation/api'
import type { DatasetOptions, DatasetPreview, DatasetVersion } from './api'

const props = defineProps<{
  projectId: string
  base?: DatasetVersion | null
  run?: ValidationRun | null
}>()
const emit = defineEmits<{ close: []; created: [version: DatasetVersion] }>()
const name = ref(''),
  description = ref(''),
  batches = ref<ImportBatch[]>([]),
  batchIds = ref<string[]>([])
const excludeTrashed = ref(false)
const train = ref<number | null>(props.base?.options.train_percent ?? 80),
  val = ref<number | null>(props.base?.options.val_percent ?? 20),
  test = ref<number | null>(props.base?.options.test_percent ?? 0),
  seed = ref<number | null>(props.base?.options.seed ?? 42)
const preview = ref<DatasetPreview | null>(null),
  checking = ref(false),
  saving = ref(false),
  acknowledged = ref(false),
  error = ref(''),
  batchError = ref('')
let requestId = crypto.randomUUID(),
  controller: AbortController | undefined,
  sequence = 0
const options = computed<DatasetOptions>(() => ({
  base_version_id: props.base?.id ?? null,
  exclude_trashed: excludeTrashed.value,
  batch_ids: batchIds.value,
  train_percent: train.value ?? 0,
  val_percent: val.value ?? 0,
  test_percent: test.value ?? 0,
  seed: seed.value ?? 42,
}))
const valid = computed(
  () =>
    train.value !== null &&
    val.value !== null &&
    test.value !== null &&
    seed.value !== null &&
    train.value > 0 &&
    val.value > 0 &&
    test.value >= 0 &&
    train.value + val.value + test.value === 100,
)
const batchOptions = computed(() =>
  batches.value.map((item) => ({ label: item.name, value: item.id })),
)
watch(
  options,
  () => {
    sequence++
    controller?.abort()
    checking.value = false
    preview.value = null
    acknowledged.value = false
    requestId = crypto.randomUUID()
  },
  { deep: true },
)
watch([name, description], () => {
  requestId = crypto.randomUUID()
})
async function loadBatches() {
  batchError.value = ''
  try {
    batches.value = await request<ImportBatch[]>(`${projectPath(props.projectId)}/imports`)
  } catch (cause) {
    batchError.value = message(cause)
  }
}
async function check() {
  if (!valid.value || checking.value) return
  controller?.abort()
  controller = new AbortController()
  const current = ++sequence
  checking.value = true
  preview.value = null
  error.value = ''
  acknowledged.value = false
  try {
    const result = await request<DatasetPreview>(
      `${projectPath(props.projectId)}/datasets/preview${props.run ? '?review_run=' + encodeURIComponent(props.run.id) : ''}`,
      {
        method: 'POST',
        body: JSON.stringify(options.value),
        signal: controller.signal,
        timeoutMs: 120000,
      },
    )
    if (current === sequence) {
      preview.value = result
      requestId = crypto.randomUUID()
    }
  } catch (cause) {
    if (current === sequence) error.value = message(cause)
  } finally {
    if (current === sequence) checking.value = false
  }
}
async function create() {
  if (
    !preview.value ||
    preview.value.report.errors.length ||
    saving.value ||
    !name.value.trim() ||
    (preview.value.report.warnings.length && !acknowledged.value)
  )
    return
  saving.value = true
  error.value = ''
  try {
    const result = await request<DatasetVersion>(`${projectPath(props.projectId)}/datasets`, {
      method: 'POST',
      body: JSON.stringify({
        ...options.value,
        source_validation_id: props.run?.id,
        name: name.value.trim(),
        description: description.value.trim(),
        fingerprint: preview.value.fingerprint,
        request_id: requestId,
      }),
      timeoutMs: 120000,
    })
    emit('created', result)
  } catch (cause) {
    error.value = message(cause)
  } finally {
    saving.value = false
  }
}
onMounted(loadBatches)
onMounted(() => {
  if (props.run) void check()
})
onUnmounted(() => {
  sequence++
  controller?.abort()
})
</script>
<template>
  <AppDialog
    :title="base ? '创建迭代版本' : '创建数据集版本'"
    wide
    :busy="saving"
    @close="emit('close')"
  >
    <NForm :disabled="saving" label-placement="top" @submit.prevent="create"
      ><div class="dialog-body">
        <template v-if="run && base">
          <p class="dataset-origin">{{ run.name }} <span> / </span> 基础版本 · {{ base.name }}</p>
          <ReviewChanges
            v-if="preview?.review_images"
            :project-id="projectId"
            :run-id="run.id"
            :preview="preview"
            :rows="preview.review_images"
            :base="base"
            :options="options"
          />
          <p v-else-if="checking" role="status">正在比较基础快照与工作区标注…</p>
        </template>
        <NFormItem label="版本名称" required
          ><NInput
            v-model:value="name"
            :maxlength="80"
            :input-props="{ 'aria-label': '版本名称' }"
            placeholder="例如：V1 首批现场数据"
        /></NFormItem>
        <component :is="run ? 'details' : 'div'" class="version-options">
          <summary v-if="run">版本说明与图片来源</summary>
          <NFormItem label="版本说明"
            ><NInput
              v-model:value="description"
              :maxlength="1000"
              :input-props="{ 'aria-label': '版本说明' }"
              placeholder="记录新增数据、标注修正和使用目的"
          /></NFormItem>
          <NAlert v-if="base" type="info" :show-icon="false" class="feedback"
            >基于「{{
              base.name
            }}」。保留已有图片的划分和类别序号，独立新来源加入训练集；同源视频的新帧继承原集合。快照使用当前已保存标注，评估样本变化会单独提示。</NAlert
          >
          <NCheckbox v-if="base" v-model:checked="excludeTrashed"
            >从新版本排除回收站图片（旧版本保留；评估基准可能变化）</NCheckbox
          >
          <NFormItem label="图片来源"
            ><NSelect
              v-model:value="batchIds"
              multiple
              clearable
              filterable
              :options="batchOptions"
              placeholder="全部导入批次（仅包含已标注和无目标图片）"
              aria-label="版本图片来源"
          /></NFormItem>
          <p class="muted">
            {{
              base
                ? '所选批次用于补充新数据，基础版本已有图片仍全部检查。'
                : '仅纳入已保存标注和已确认无目标的图片，请在创建前检查标注质量。'
            }}批次选择最多列出最近 50 个，清空选择代表全部批次。
          </p>
          <NAlert v-if="batchError" type="warning" :show-icon="false"
            >批次读取失败，仍可使用全部批次。<NButton @click="loadBatches"
              >重试读取</NButton
            ></NAlert
          >
          <div v-if="!base" class="dataset-ratios">
            <NFormItem label="训练集 %"
              ><NInputNumber
                v-model:value="train"
                :min="1"
                :max="99"
                :precision="0"
                :input-props="{ 'aria-label': '训练集比例' }"
            /></NFormItem>
            <NFormItem label="验证集 %"
              ><NInputNumber
                v-model:value="val"
                :min="1"
                :max="99"
                :precision="0"
                :input-props="{ 'aria-label': '验证集比例' }"
            /></NFormItem>
            <NFormItem label="测试集 %"
              ><NInputNumber
                v-model:value="test"
                :min="0"
                :max="98"
                :precision="0"
                :input-props="{ 'aria-label': '测试集比例' }"
            /></NFormItem>
            <NFormItem label="划分种子"
              ><NInputNumber
                v-model:value="seed"
                :min="0"
                :max="2147483647"
                :precision="0"
                :input-props="{ 'aria-label': '划分种子' }"
            /></NFormItem>
          </div>
          <p class="muted">
            同一视频按内容来源整体分组，实际比例可能有偏差。先检查标注、类别、原图是否存在及文件大小，再固定版本；导出时还会校验原图内容。
          </p>
        </component>
        <NAlert v-if="!valid" type="warning" :show-icon="false"
          >训练和验证比例需大于 0，三项比例之和应为 100。</NAlert
        >
        <NButton :loading="checking" :disabled="!valid || saving" @click="check">{{
          preview ? '重新检查' : '运行检查'
        }}</NButton>
        <div v-if="preview" class="dataset-preview">
          <component
            :is="
              run && !preview.report.errors.length && !preview.report.warnings.length
                ? 'details'
                : 'div'
            "
            class="version-options"
          >
            <summary v-if="run && !preview.report.errors.length && !preview.report.warnings.length">
              查看数据划分与类别统计
            </summary>
            <DatasetReportView :report="preview.report" :iteration="!!base" /> </component
          ><NCheckbox
            v-if="preview.report.warnings.length && !preview.report.errors.length"
            v-model:checked="acknowledged"
            :disabled="saving"
            >我已查看检查提示，确认按此方案创建版本</NCheckbox
          >
        </div>
        <NAlert v-if="error" type="error" :show-icon="false" class="feedback" role="alert">{{
          error
        }}</NAlert>
      </div>
      <footer class="dialog-footer">
        <NButton :disabled="saving" @click="emit('close')">取消</NButton
        ><NButton
          type="primary"
          attr-type="submit"
          :loading="saving"
          :disabled="
            saving ||
            !name.trim() ||
            !preview ||
            !!preview.report.errors.length ||
            (!!preview.report.warnings.length && !acknowledged)
          "
          >创建版本</NButton
        >
      </footer></NForm
    >
  </AppDialog>
</template>
<style scoped>
.dataset-origin {
  color: var(--muted);
  margin: 0 0 12px;
}
.dataset-origin span {
  margin: 0 6px;
}
details.version-options {
  margin: 12px 0;
  border-top: 1px solid var(--border);
  padding: 8px 0;
}
.version-options summary {
  cursor: pointer;
  padding: 5px 0;
}
</style>
