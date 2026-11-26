<script setup lang="ts">
import { computed } from 'vue'
import { NAlert } from 'naive-ui'
import { activeStates, type Judgment } from './api'
import { resultSummary } from './resultSummary'

const props = defineProps<{
  value?: Judgment
  historical?: boolean
  state?: string
  error?: string
  compactVerdict?: boolean
  resultMessage?: string
}>()
const summary = computed(() =>
  props.compactVerdict &&
  activeStates.has(props.state ?? '') &&
  props.value?.scope === 'current' &&
  ['pass', 'fail'].includes(props.value.outcome)
    ? { title: '检测中', detail: '检测结束后显示最终结果。', tone: 'info' as const }
    : resultSummary(props.value, props),
)
const verdict = computed(() =>
  props.compactVerdict &&
  props.value &&
  props.value.scope === 'final' &&
  ['pass', 'fail'].includes(props.value.outcome)
    ? props.value.outcome === 'pass'
      ? 'OK'
      : 'NG'
    : '',
)
</script>
<template>
  <NAlert
    :type="verdict === 'NG' ? 'error' : summary.tone"
    :show-icon="false"
    class="judgment-summary"
    :class="{ 'compact-verdict': verdict }"
  >
    <strong>{{ verdict || summary.title }}</strong>
    <span v-if="verdict" class="verdict-scope">最终结果</span>
    <span>{{
      verdict && resultMessage ? resultMessage.replace(/^(OK|NG)\s*·\s*/, '') : summary.detail
    }}</span>
  </NAlert>
</template>
<style scoped>
.judgment-summary strong {
  font-size: 13px;
  margin-right: 14px;
}
.judgment-summary span {
  font-size: 12px;
}
.compact-verdict strong {
  font-size: 28px;
  font-weight: 700;
}
.verdict-scope {
  margin-right: 12px;
}
</style>
