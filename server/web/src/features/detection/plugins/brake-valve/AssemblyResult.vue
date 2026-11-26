<script setup lang="ts">
import { computed } from 'vue'
import { NTag } from 'naive-ui'
import type { DetectionResult } from '../../api'

const props = defineProps<{
  scene: DetectionResult['scene']
  completed: boolean
  historical: boolean
}>()
const details = computed(() => props.scene.details ?? {})
const partLabels: Record<string, string> = {
  visible: '位置匹配',
  covered: '覆盖保留',
  unconfirmed: '尚未确认',
  empty: '空位或证据冲突',
  pending: '等待后续步骤',
}
function rows(value: unknown): Record<string, unknown>[] {
  return Array.isArray(value)
    ? value.filter(
        (item): item is Record<string, unknown> =>
          !!item && typeof item === 'object' && !Array.isArray(item),
      )
    : []
}
const parts = computed(() => rows(details.value.parts))
const steps = computed(() => rows(details.value.completed))
const revocationLabels: Record<string, string> = {
  gap: '观测中断，须重新直接确认',
  truncated: '观测不完整，须重新直接确认',
  empty: '空位证据已撤销此零件或其覆盖件的安装历史',
}
const final = computed(
  () => props.completed && props.scene.terminal && ['pass', 'fail'].includes(props.scene.outcome),
)
const title = computed(() =>
  final.value
    ? props.scene.outcome === 'pass'
      ? '本件检查通过'
      : '本件检查未通过'
    : props.historical
      ? '检测已结束 · 未完成最终判定'
      : details.value.mode === 'continuous'
        ? '装配持续检查中'
        : '装配检查进行中',
)
const label = (value: unknown) =>
  typeof value === 'string' || typeof value === 'number' ? String(value) : '—'
</script>
<template>
  <section class="assembly-result" aria-label="装配检查结果">
    <div class="result-heading">
      <h3>{{ title }}</h3>
      <NTag
        :type="final ? (scene.outcome === 'pass' ? 'success' : 'error') : 'info'"
        :bordered="false"
        size="small"
        >{{ historical ? '会话记录' : '当前会话' }}</NTag
      >
    </div>
    <p>{{ scene.message }}</p>
    <div class="progress">
      <span>当前步骤：{{ label(details.step_name) }}</span
      ><span
        >连续确认 {{ label(details.confirm_hits) }} / {{ label(details.confirm_frames) }} 帧</span
      ><span
        >{{ details.mode === 'continuous' ? '本轮确认已用' : '步骤已用' }}
        {{ label(details.elapsed_seconds) }} / {{ label(details.timeout_seconds) }} 秒</span
      >
    </div>
    <div class="parts">
      <div v-for="part in parts" :key="label(part.id)">
        <span>{{ label(part.name) }}</span
        ><strong
          :class="{
            confirmed: part.state === 'covered' || (part.state === 'visible' && part.confirmed),
            conflict: part.state === 'empty',
          }"
          >{{ partLabels[label(part.state)] ?? '未知状态' }}</strong
        ><small v-if="part.state === 'covered'"
          >由 {{ label(parts.find((item) => item.id === part.covering)?.name) }} 覆盖</small
        >
        <small v-if="part.confirmed_sequence != null"
          >最近直接确认：帧 {{ label(part.confirmed_sequence) }}</small
        >
        <small v-else-if="typeof part.direct_hits === 'number'"
          >直接确认 {{ part.direct_hits }} / {{ label(details.confirm_frames) }} 帧</small
        >
        <small v-if="part.revoked_reason" class="revoked">{{
          revocationLabels[label(part.revoked_reason)] ?? '证据已撤销，须重新确认'
        }}</small>
      </div>
    </div>
    <p v-if="steps.length" class="completed-steps">
      步骤达成记录：{{
        steps.map((step) => `${label(step.name)}（帧 ${label(step.sequence)}）`).join(' → ')
      }}
    </p>
    <p v-if="details.mode === 'continuous'">
      步骤记录表示曾经达成，不代表当前仍符合要求；请以当前判定和零件证据为准。
    </p>
    <p v-if="historical" class="record-note">
      本记录属于当前选择的检测会话，不能用于下一件产品。关键画面按平台保存策略抽样保留，不保存逐帧录像。
    </p>
  </section>
</template>
<style scoped>
.assembly-result {
  border: 1px solid var(--border);
  background: var(--surface);
  border-radius: 8px;
  padding: 18px;
  display: grid;
  gap: 14px;
}
.result-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
h3 {
  font-size: 15px;
  margin: 0;
  color: var(--text);
}
p {
  font-size: 12px;
  line-height: 1.7;
  color: var(--muted);
  margin: 0;
}
.progress {
  display: flex;
  flex-wrap: wrap;
  gap: 18px;
  font-size: 12px;
  color: var(--muted);
}
.parts {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 120px), 1fr));
  gap: 8px;
}
.parts > div {
  background: var(--surface-soft);
  border-radius: 5px;
  padding: 10px 12px;
  display: grid;
  gap: 7px;
  font-size: 12px;
}
strong {
  font-weight: 500;
  color: var(--subtle);
}
strong.confirmed {
  color: var(--success);
}
strong.conflict {
  color: var(--warning);
}
.revoked {
  color: var(--warning);
}
small,
.record-note {
  color: var(--subtle);
  font-size: 11px;
}
.completed-steps {
  border-top: 1px solid var(--border);
  padding-top: 12px;
}
</style>
