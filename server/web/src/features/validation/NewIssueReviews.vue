<script setup lang="ts">
import { onUnmounted, ref } from 'vue'
import { NAlert, NButton } from 'naive-ui'
import { ListPlus } from '@lucide/vue'
import { message, request } from '../../lib/http'
import { projectPath } from '../projects/api'

const props = defineProps<{
  projectId: string
  runId: string
  baselineId: string
  total: number
  editable: boolean
}>()
const emit = defineEmits<{ close: [] }>()
const busy = ref(false),
  error = ref('')
interface QueueReceipt {
  added: number
  existing: number
  trashed: number
}
const receipt = ref<QueueReceipt | null>(null)
const controller = new AbortController()
async function enqueue() {
  if (busy.value || !props.editable || !props.total) return
  busy.value = true
  error.value = ''
  try {
    receipt.value = await request<QueueReceipt>(
      `${projectPath(props.projectId)}/validations/${props.runId}/new-issue-reviews?baseline=${encodeURIComponent(props.baselineId)}`,
      { method: 'POST', signal: controller.signal },
    )
  } catch (cause) {
    if (!controller.signal.aborted) error.value = message(cause)
  } finally {
    busy.value = false
  }
}
onUnmounted(() => controller.abort())
</script>
<template>
  <div class="new-issues">
    <header class="panel-heading">
      <div>
        <h3>
          新增问题图片 <small>{{ total }} 张</small>
        </h3>
        <p>基准模型在这些图片上误检和漏检均为零，当前模型出现了误检或漏检。</p>
      </div>
      <div v-if="total" class="project-header-actions">
        <RouterLink
          :to="{
            path: `/projects/${projectId}/validation`,
            query: { view: 'reviews', run: runId, new_issues_baseline: baselineId, status: 'all' },
          }"
          @click="emit('close')"
          >查看新增问题复核</RouterLink
        >
        <NButton v-if="editable && !receipt" :loading="busy" @click="enqueue"
          ><ListPlus :size="16" />将 {{ total }} 张加入复核</NButton
        >
      </div>
    </header>
    <NAlert v-if="error" type="error" :show-icon="false" role="alert">{{ error }}</NAlert>
    <p v-if="receipt" class="receipt" role="status">
      已加入 {{ receipt.added }} 张 · 已在复核队列 {{ receipt.existing }} 张
      <template v-if="receipt.trashed"> · 回收站跳过 {{ receipt.trashed }} 张</template>
    </p>
  </div>
</template>
<style scoped>
.new-issues {
  margin: 18px 0 12px;
}
h3 small {
  font-size: 13px;
  color: var(--muted);
  font-weight: 500;
  margin-left: 6px;
}
.receipt {
  display: flex;
  gap: 10px;
  align-items: baseline;
  color: var(--muted);
}
</style>
