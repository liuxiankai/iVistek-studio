<script setup lang="ts">
import { computed } from 'vue'
import { NAlert } from 'naive-ui'
import type { Session, DetectionResult } from '../api'
import { sceneUIRegistry } from './registry'
import PluginBoundary from './PluginBoundary.vue'

const props = defineProps<{
  session: Session
  result: Partial<DetectionResult> | null
  historical: boolean
}>()
const entry = computed(() => sceneUIRegistry.get(props.session.context.plugin_id))
const error = computed(() => {
  const context = props.session.context
  const issue = sceneUIRegistry.compatibility(
    context.plugin_id,
    context.plugin_contract,
    'result',
    context.task,
  )
  if (issue) return issue
  if (!props.result?.scene) return ''
  if (props.result.plugin_result_version !== context.plugin_contract?.result_version)
    return '结果版本与会话记录不匹配，已停止展示场景判定。'
  try {
    if (!entry.value?.acceptsResult(props.result.scene))
      return '场景结果格式无效，已停止展示场景判定。'
  } catch {
    return '场景结果解析失败，已停止展示场景判定。'
  }
  return ''
})
const hint = computed(
  () => error.value || (props.historical ? entry.value?.emptyMessage : entry.value?.waitingMessage),
)
</script>
<template>
  <PluginBoundary :key="`${session.id}:${session.context.plugin_id}`">
    <NAlert
      v-if="error || (!result?.scene && hint)"
      :type="error ? 'warning' : 'info'"
      :show-icon="false"
    >
      {{ hint }}
    </NAlert>
    <component
      :is="entry.resultComponent"
      v-else-if="entry?.resultComponent && (result?.scene || entry.renderWithoutResult)"
      :scene="result?.scene"
      :categories="session.context.categories"
      :completed="session.state === 'completed'"
      :historical="historical"
    />
  </PluginBoundary>
</template>
