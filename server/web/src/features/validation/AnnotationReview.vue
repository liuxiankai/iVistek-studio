<script setup lang="ts">
import { computed, nextTick, onUnmounted, ref, watch } from 'vue'
import { NAlert, NButton, NCheckbox, NInput, NTag } from 'naive-ui'
import { request, message } from '../../lib/http'
import { projectPath } from '../projects/api'
import ValidationImageDialog from './ValidationImageDialog.vue'
import { reviewLabels, type ReviewImage, type ValidationRun } from './api'

const props = defineProps<{
  projectId: string
  image: ReviewImage
  revision: number
  sourceCategory?: string
  emptyDraft: boolean
  readonly: boolean
  prepare: (complete: boolean) => Promise<number | null>
}>()
const emit = defineEmits<{
  busy: [value: boolean]
  updated: [image: ReviewImage]
  reload: []
  next: []
}>()
const note = ref(''),
  error = ref(''),
  busy = ref(false),
  saved = ref(''),
  sourceRun = ref<ValidationRun | null>(null),
  loadingSource = ref(false)
const advance = ref(false)
const controller = new AbortController()
const status = computed(() =>
  props.image.review.status !== 'pending' &&
  props.revision !== props.image.review.annotation_revision
    ? 'pending'
    : props.image.review.status,
)
watch(
  () => props.image,
  () => {
    note.value = props.image.review.note
    error.value = ''
    saved.value = ''
    sourceRun.value = null
  },
  { immediate: true },
)
async function update(value: 'confirmed' | 'corrected' | 'pending') {
  if (props.readonly || busy.value) return
  busy.value = true
  emit('busy', true)
  error.value = ''
  saved.value = ''
  let completed = false
  try {
    const revision = await props.prepare(value !== 'pending')
    if (revision === null) {
      error.value = '标注尚未保存成功，请先处理保存提示。'
      return
    }
    const image = await request<ReviewImage>(
      `${projectPath(props.projectId)}/reviews/${props.image.review.run_id}/${props.image.id}`,
      {
        method: 'PUT',
        body: JSON.stringify({
          status: value,
          version: props.image.review.version,
          annotation_revision: revision,
          note: note.value,
        }),
        signal: controller.signal,
      },
    )
    emit('updated', image)
    await nextTick()
    completed = value !== 'pending'
    saved.value = value === 'pending' ? '已重新加入待复核' : '复核结果已保存，可继续下一张'
  } catch (cause) {
    if (!controller.signal.aborted) error.value = message(cause)
  } finally {
    busy.value = false
    emit('busy', false)
  }
  if (completed && advance.value) emit('next')
}
async function source() {
  const imageId = props.image.id
  loadingSource.value = true
  error.value = ''
  try {
    const result = await request<ValidationRun>(
      `${projectPath(props.projectId)}/validations/${props.image.review.run_id}`,
      { signal: controller.signal },
    )
    if (!controller.signal.aborted && props.image.id === imageId) sourceRun.value = result
  } catch (cause) {
    if (!controller.signal.aborted) error.value = message(cause)
  } finally {
    loadingSource.value = false
  }
}
onUnmounted(() => controller.abort())
</script>
<template>
  <section class="annotation-review" aria-label="问题复核操作">
    <div class="review-description">
      <NTag size="small" :type="status === 'pending' ? 'warning' : 'success'">{{
        reviewLabels[status]
      }}</NTag
      ><strong :title="image.review.run_name">{{ image.review.model_name }}</strong
      ><span>原验证：误检 {{ image.review.fp }} · 漏检 {{ image.review.fn }}</span
      ><NButton size="small" :loading="loadingSource" :disabled="busy" @click="source"
        >查看原验证画面</NButton
      >
    </div>
    <p>
      来源数据集 {{ image.review.dataset_name }} · 当前编辑工作区标注<span
        v-if="image.review.stale || revision !== image.review.annotation_revision"
      >
        · 标注已更新，请再次复核</span
      >
    </p>
    <div class="review-actions">
      <NInput
        v-model:value="note"
        :input-props="{ 'aria-label': '复核备注' }"
        placeholder="复核备注（可选）"
        :maxlength="1000"
        :disabled="readonly || busy"
      /><NButton :disabled="readonly || busy" @click="update('confirmed')">标注无误</NButton
      ><NButton
        type="primary"
        :disabled="readonly || busy"
        :loading="busy"
        @click="update('corrected')"
        >标注已修正</NButton
      ><NButton v-if="status !== 'pending'" :disabled="readonly || busy" @click="update('pending')"
        >重新复核</NButton
      >
      <NCheckbox v-if="!readonly || busy" v-model:checked="advance" :disabled="busy"
        >保存后打开下一张待复核图</NCheckbox
      >
    </div>
    <p v-if="emptyDraft" class="muted">确认复核时会保存标注；空标注将标记为无目标。</p>
    <NAlert v-if="error" type="error" :show-icon="false" role="alert"
      >{{ error }}
      <NButton size="tiny" :disabled="busy" @click="emit('reload')"
        >重新加载复核信息</NButton
      ></NAlert
    >
    <p v-if="saved" role="status">{{ saved }}</p>
  </section>
  <ValidationImageDialog
    v-if="sourceRun"
    :project-id="projectId"
    :run="sourceRun"
    :category-id="sourceCategory"
    :image-id="image.id"
    :previous="false"
    :next="false"
    @close="sourceRun = null"
  />
</template>
<style scoped>
.annotation-review {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 12px 16px;
  margin-bottom: 8px;
}
.review-description,
.review-actions {
  display: flex;
  align-items: center;
  gap: 12px;
}
.review-actions .n-input {
  max-width: 450px;
}
.annotation-review p {
  font-size: 12px;
  margin: 8px 0;
  color: var(--muted);
}
</style>
