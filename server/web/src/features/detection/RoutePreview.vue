<script setup lang="ts">
import { onUnmounted, ref, watch } from 'vue'
import { NAlert, NButton, NFormItem, NInput } from 'naive-ui'
import AppDialog from '../../components/AppDialog.vue'
import { message, request } from '../../lib/http'
import type { Application, SessionContext } from './api'
import AttributeFields from './AttributeFields.vue'

const props = defineProps<{ application: Application }>()
const emit = defineEmits<{ close: [] }>()
const item = ref(''),
  attributes = ref<Record<string, string>>({}),
  valid = ref(true),
  busy = ref(false),
  error = ref(''),
  result = ref<SessionContext>()
let controller: AbortController | undefined
function clear() {
  controller?.abort()
  result.value = undefined
  error.value = ''
  busy.value = false
}
watch([item, attributes, valid, () => props.application.revision], clear, { deep: true })
async function check() {
  if (!valid.value || busy.value) return
  clear()
  busy.value = true
  const current = (controller = new AbortController())
  try {
    const response = await request<SessionContext>(
      `/detection/apps/${props.application.id}/resolve`,
      {
        method: 'POST',
        signal: current.signal,
        body: JSON.stringify({
          revision: props.application.revision,
          inspection_item: item.value.trim(),
          attributes: attributes.value,
        }),
      },
    )
    if (!current.signal.aborted) result.value = response
  } catch (cause) {
    if (!current.signal.aborted) error.value = message(cause)
  } finally {
    if (!current.signal.aborted) busy.value = false
  }
}
onUnmounted(() => controller?.abort())
</script>
<template>
  <AppDialog title="验证方案匹配" @close="emit('close')">
    <div class="dialog-body">
      <p>输入现场请求的检测项和业务属性，验证已保存应用的匹配结果。此操作不会启动检测。</p>
      <NFormItem label="检测项编号"
        ><NInput
          v-model:value="item"
          :maxlength="60"
          :input-props="{ 'aria-label': '匹配检测项编号' }"
      /></NFormItem>
      <NFormItem label="业务属性"
        ><AttributeFields v-model="attributes" @valid="valid = $event"
      /></NFormItem>
      <NAlert v-if="error" type="error" :show-icon="false" role="alert">{{ error }}</NAlert>
      <NAlert v-if="result" type="success" :show-icon="false"
        >匹配方案：{{ result.plan_name }}<br />项目：{{ result.project_name || '无需项目'
        }}<br />视频源：{{ result.source_name }}<br />检测方式：{{
          result.model_name || '图像检查'
        }}
        · 场景：{{ result.plugin_name }}<br />仅验证路由；运行条件在启动时检查。</NAlert
      >
    </div>
    <footer class="dialog-footer">
      <NButton @click="emit('close')">关闭</NButton
      ><NButton type="primary" :loading="busy" :disabled="busy || !valid" @click="check"
        >验证匹配</NButton
      >
    </footer>
  </AppDialog>
</template>
<style scoped>
p {
  color: var(--muted);
  font-size: 12px;
  line-height: 1.7;
}
</style>
