<script setup lang="ts">
import { onMounted, onUnmounted, ref } from 'vue'
import { NAlert, NButton } from 'naive-ui'
import AppDialog from '../../components/AppDialog.vue'
import { request, message } from '../../lib/http'
import { projectPath, type Page } from '../projects/api'
import type { ResultCard } from './api'
const props = defineProps<{
  projectId: string
  runId: string
  kind?: string
  category?: string | null
  categoryLabel?: string
  imageId?: string
}>()
const emit = defineEmits<{
  close: []
  added: [result: { added: number; existing: number; total: number }]
}>()
const loading = ref(true),
  busy = ref(false),
  total = ref(0),
  error = ref('')
const controller = new AbortController()
const kind = props.kind && props.kind !== 'all' ? props.kind : 'problems'
async function submit() {
  if (busy.value || !total.value) return
  busy.value = true
  error.value = ''
  try {
    emit(
      'added',
      await request<{ added: number; existing: number; total: number }>(
        `${projectPath(props.projectId)}/validations/${props.runId}/reviews`,
        {
          method: 'POST',
          body: JSON.stringify({
            kind,
            category: props.category || null,
            image_id: props.imageId || null,
          }),
          signal: controller.signal,
        },
      ),
    )
  } catch (cause) {
    if (!controller.signal.aborted) error.value = message(cause)
  } finally {
    busy.value = false
  }
}
onMounted(async () => {
  try {
    if (props.imageId) total.value = 1
    else {
      const query = new URLSearchParams({ kind })
      if (props.category) query.set('category', props.category)
      total.value = (
        await request<Page<ResultCard>>(
          `${projectPath(props.projectId)}/validations/${props.runId}/images?${query}`,
          { signal: controller.signal },
        )
      ).total
    }
  } catch (cause) {
    if (!controller.signal.aborted) error.value = message(cause)
  } finally {
    loading.value = false
  }
})
onUnmounted(() => controller.abort())
</script>
<template>
  <AppDialog title="加入问题复核" :busy="busy" @close="emit('close')"
    ><div class="dialog-body">
      <p v-if="categoryLabel || kind !== 'problems'">
        <strong
          >{{ categoryLabel || '全部类别' }} ·
          {{
            kind === 'false_positive' ? '误检' : kind === 'false_negative' ? '漏检' : '误检与漏检'
          }}</strong
        >
      </p>
      <p>
        {{
          loading
            ? '正在统计图片…'
            : `将当前条件下的 ${total} 张问题图片加入复核列表，已加入的图片自动跳过。`
        }}
      </p>
      <p class="muted">
        复核时编辑当前工作区标注，并保留来源模型与验证记录。完成修正后，创建新的数据集版本用于后续训练或验证。
      </p>
      <NAlert v-if="error" type="error" :show-icon="false" role="alert">{{ error }}</NAlert>
    </div>
    <footer class="dialog-footer">
      <NButton :disabled="busy" @click="emit('close')">取消</NButton
      ><NButton type="primary" :loading="busy" :disabled="loading || busy || !total" @click="submit"
        >加入复核列表</NButton
      >
    </footer></AppDialog
  >
</template>
