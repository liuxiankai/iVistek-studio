<script setup lang="ts">
import { ref, watchPostEffect } from 'vue'
import { NButton, NCard, NModal } from 'naive-ui'
import { X } from '@lucide/vue'

const props = defineProps<{ title: string; busy?: boolean; wide?: boolean }>()
const emit = defineEmits<{ close: [] }>()
const body = ref<HTMLElement>()
function close(show: boolean) {
  if (!show && !props.busy) emit('close')
}
function focusInput() {
  const container = body.value?.closest('[role="dialog"]')
  if (!container || container.contains(document.activeElement)) return
  const target =
    body.value?.querySelector<HTMLElement>('input:not([disabled]), textarea:not([disabled])') ??
    container.querySelector<HTMLElement>('button:not([disabled])')
  target?.focus()
}
watchPostEffect(() => {
  if (body.value) focusInput()
})
</script>

<template>
  <NModal
    :show="true"
    :mask-closable="false"
    :close-on-esc="!busy"
    :auto-focus="false"
    @update:show="close"
    @after-enter="focusInput"
  >
    <NCard
      class="app-dialog"
      :class="{ wide }"
      :title="title"
      :bordered="false"
      role="dialog"
      aria-modal="true"
      :aria-label="title"
      :content-style="{ padding: '0' }"
    >
      <template #header-extra>
        <NButton quaternary circle aria-label="关闭弹窗" :disabled="busy" @click="emit('close')"
          ><X :size="19"
        /></NButton>
      </template>
      <div ref="body"><slot /></div>
    </NCard>
  </NModal>
</template>
