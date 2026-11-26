<script setup lang="ts">
import { computed } from 'vue'
import { NButton } from 'naive-ui'
import { validInputSize } from './modelInputSize'

const props = defineProps<{
  trainingSize?: number
  currentSize: number | null
  disabled?: boolean
  locked?: boolean
}>()
const emit = defineEmits<{ apply: [size: number] }>()
const size = computed(() => validInputSize(props.trainingSize))
function apply() {
  if (size.value && !props.disabled && !props.locked) emit('apply', size.value)
}
</script>

<template>
  <div v-if="size" class="hint model-input-size-hint">
    <span>该模型的训练输入尺寸为 {{ size }}。</span>
    <template v-if="size !== currentSize">
      <span v-if="locked">本次对比保持原验证尺寸，确保比较条件一致。</span>
      <template v-else>
        <span>当前尺寸不同，可能影响小目标识别；建议先按训练尺寸验证。</span>
        <NButton size="tiny" :disabled="disabled" @click="apply">使用训练尺寸</NButton>
      </template>
    </template>
  </div>
</template>

<style scoped>
.model-input-size-hint {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}
</style>
