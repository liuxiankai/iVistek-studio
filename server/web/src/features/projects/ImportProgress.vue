<script setup lang="ts">
import { NProgress } from 'naive-ui'
import { Check } from '@lucide/vue'
defineProps<{
  title: string
  detail: string
  percentage: number | null
  steps: string[]
  step: number
}>()
</script>
<template>
  <div class="import-progress" role="status" aria-live="polite">
    <ol class="import-stage-list" aria-label="导入阶段">
      <li
        v-for="(label, index) in steps"
        :key="label"
        :class="{ current: index === step, done: index < step }"
        :aria-current="index === step ? 'step' : undefined"
      >
        <span
          ><Check v-if="index < step" :size="12" /><template v-else>{{ index + 1 }}</template></span
        >{{ label }}
      </li>
    </ol>
    <div class="import-progress-heading">
      <strong>{{ title }}</strong
      ><b>{{ percentage === null ? '处理中' : `${percentage}%` }}</b>
    </div>
    <NProgress
      v-if="percentage !== null"
      type="line"
      :percentage="percentage"
      :show-indicator="false"
      :height="7"
      :processing="percentage < 100"
      :aria-label="title"
    />
    <div v-else class="import-indeterminate" role="progressbar" :aria-label="title"><span /></div>
    <p>{{ detail }}</p>
  </div>
</template>
