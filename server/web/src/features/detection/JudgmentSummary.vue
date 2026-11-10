<script setup lang="ts">
import { computed } from 'vue'
import { NAlert } from 'naive-ui'
import type { Judgment } from './api'

const props = defineProps<{ value?: Judgment; historical?: boolean }>()
const valid = computed(
  () =>
    !!props.value &&
    props.value.version === 1 &&
    ['current', 'final', 'historical'].includes(props.value.scope) &&
    ['observed', 'incomplete', 'pass', 'fail'].includes(props.value.outcome) &&
    (props.value.scope !== 'final' || ['pass', 'fail'].includes(props.value.outcome)),
)
const labels = {
  unknown: '暂无判定',
  observed: '仅观测',
  incomplete: '待确认',
  pass: '符合要求',
  fail: '不符合要求',
}
const scope = computed(() =>
  props.value?.scope === 'final'
    ? '最终判定'
    : props.historical || props.value?.scope === 'historical'
      ? '历史观测'
      : '当前判定',
)
const tone = computed(() =>
  !valid.value || scope.value === '历史观测'
    ? 'info'
    : props.value?.outcome === 'pass'
      ? 'success'
      : props.value?.outcome === 'fail'
        ? 'warning'
        : 'info',
)
</script>
<template>
  <NAlert :type="tone" :show-icon="false" class="judgment-summary">
    <strong>{{ valid && value ? `${scope} · ${labels[value.outcome]}` : '暂无有效判定' }}</strong>
    <span v-if="valid && scope === '当前判定'">结果会随观测变化，不代表本次检测已完成。</span>
    <span v-else-if="valid && scope === '历史观测'"
      >这是当时保存的观测，不是最终判定，也不代表当前现场状态。</span
    >
    <span v-else-if="valid">本次检测已完成；最终判定仅属于此会话。</span>
    <span v-else>{{
      historical ? '本次会话没有有效最终判定。' : '等待有效观测；画面失效时不沿用先前判定。'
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
</style>
