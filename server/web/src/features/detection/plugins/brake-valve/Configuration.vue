<script setup lang="ts">
import { computed } from 'vue'
import type { EditorContext, SceneConfig } from '../contract'
import type { AssemblyConfig } from './brakeValve'
import BrakeValveForm from './BrakeValveForm.vue'

defineProps<{ context: EditorContext; disabled: boolean }>()
const model = defineModel<SceneConfig>({ required: true })
// The adapter's readConfig validates structure before this component is mounted.
const assembly = computed({
  get: () => model.value as unknown as AssemblyConfig,
  set: (value: AssemblyConfig) => {
    model.value = { ...value }
  },
})
</script>
<template>
  <div>
    <BrakeValveForm
      v-model="assembly"
      :categories="context.categories"
      :station-id="context.stationId"
      :source-id="context.sourceId"
      :disabled="disabled"
    />
    <p class="hint">
      步骤时限合计
      {{ assembly.steps.reduce((total, step) => total + step.timeout_seconds, 0) }}
      秒。本次时长上限仍然有效，包含模型准备时间；提前停止或画面中断不会产生合格判定。
    </p>
  </div>
</template>
<style scoped>
.hint {
  color: var(--muted);
  font-size: 12px;
}
</style>
