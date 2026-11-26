<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { NAlert, NButton, NForm, NFormItem, NInputNumber, NSwitch, NPopconfirm } from 'naive-ui'
import AppDialog from '../../../components/AppDialog.vue'
import { request, message } from '../../../lib/http'
import type { RecordPolicy } from './api'

const emit = defineEmits<{ close: []; saved: [] }>()
const policy = ref<RecordPolicy>(),
  error = ref(''),
  busy = ref(false)
const controller = new AbortController()
const valid = computed(() => {
  const value = policy.value
  return (
    !!value &&
    [value.retention_days, value.max_storage_mb, value.max_per_session].every(Number.isInteger) &&
    value.retention_days >= 1 &&
    value.retention_days <= 365 &&
    value.max_storage_mb >= 8 &&
    value.max_storage_mb <= 4096 &&
    value.max_per_session >= 10 &&
    value.max_per_session <= 1000 &&
    Number.isFinite(value.interval_seconds) &&
    value.interval_seconds >= 0.5 &&
    value.interval_seconds <= 60
  )
})
async function load() {
  error.value = ''
  policy.value = undefined
  try {
    policy.value = await request<RecordPolicy>('/detection/record-policy', {
      signal: controller.signal,
    })
  } catch (cause) {
    if (!controller.signal.aborted) error.value = message(cause)
  }
}
async function save() {
  if (!policy.value || !valid.value || busy.value) return
  busy.value = true
  error.value = ''
  const {
    revision,
    enabled,
    save_images,
    retention_days,
    max_storage_mb,
    max_per_session,
    interval_seconds,
  } = policy.value
  try {
    await request('/detection/record-policy', {
      method: 'PUT',
      body: JSON.stringify({
        revision,
        enabled,
        save_images,
        retention_days,
        max_storage_mb,
        max_per_session,
        interval_seconds,
      }),
      signal: controller.signal,
    })
    emit('saved')
    emit('close')
  } catch (cause) {
    if (!controller.signal.aborted) error.value = message(cause)
  } finally {
    busy.value = false
  }
}
onMounted(() => void load())
onUnmounted(() => controller.abort())
</script>
<template>
  <AppDialog title="关键记录保存策略" :busy="busy" @close="emit('close')">
    <div class="policy-body">
      <NAlert v-if="error" type="error" :show-icon="false"
        >{{ error }} <NButton text @click="load">重新读取</NButton></NAlert
      >
      <NForm v-if="policy" :disabled="busy" label-placement="top">
        <NFormItem label="保存关键记录"
          ><NSwitch v-model:value="policy.enabled" aria-label="保存关键记录"
        /></NFormItem>
        <NFormItem label="同时保存检测画面"
          ><NSwitch v-model:value="policy.save_images" aria-label="同时保存检测画面"
        /></NFormItem>
        <div class="fields">
          <NFormItem label="保存天数"
            ><NInputNumber
              v-model:value="policy.retention_days"
              :min="1"
              :max="365"
              :precision="0"
              :input-props="{ 'aria-label': '保存天数' }"
          /></NFormItem>
          <NFormItem label="关键记录容量（MB）"
            ><NInputNumber
              v-model:value="policy.max_storage_mb"
              :min="8"
              :max="4096"
              :precision="0"
              :input-props="{ 'aria-label': '关键记录容量' }"
          /></NFormItem>
          <NFormItem label="每次检测最多保留条数"
            ><NInputNumber
              v-model:value="policy.max_per_session"
              :min="10"
              :max="1000"
              :precision="0"
              :input-props="{ 'aria-label': '每次检测保留条数' }"
          /></NFormItem>
          <NFormItem label="场景变化抽样间隔（秒）"
            ><NInputNumber
              v-model:value="policy.interval_seconds"
              :min="0.5"
              :max="60"
              :step="0.5"
              :input-props="{ 'aria-label': '抽样间隔' }"
          /></NFormItem>
        </div>
        <p>
          当前保留 {{ policy.event_count }} 条，计入容量约
          {{ (policy.used_bytes / 1048576).toFixed(1) }}
          MB。首次观测、判定变化与最终判定优先保存，其余场景变化按间隔抽样；不保存完整视频。
        </p>
        <NAlert type="warning" :show-icon="false"
          >保存后立即按新策略清理最旧关键记录，全平台最多保留 10,000
          条；正在运行的检测也适用。会话摘要和最终判定保留。关闭保存不删除现有记录，它们仍按期限与容量清理。</NAlert
        >
      </NForm>
      <p v-else-if="!error">正在读取保存策略…</p>
    </div>
    <div class="dialog-footer">
      <NButton :disabled="busy" @click="emit('close')">取消</NButton>
      <NPopconfirm @positive-click="save"
        ><template #trigger
          ><NButton type="primary" :disabled="!valid || busy" :loading="busy"
            >保存策略</NButton
          ></template
        >按新策略保存并清理超限关键记录？清理后无法恢复画面与中间快照。</NPopconfirm
      >
    </div>
  </AppDialog>
</template>
<style scoped>
.policy-body {
  max-height: calc(100dvh - 200px);
  overflow-y: auto;
  padding: 20px 24px;
  display: grid;
  gap: 14px;
}
.fields {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 16px;
}
p {
  color: var(--muted);
  font-size: 12px;
  line-height: 1.7;
}
</style>
