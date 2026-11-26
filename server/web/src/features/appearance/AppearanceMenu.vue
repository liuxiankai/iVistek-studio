<script setup lang="ts">
import { Monitor, Moon, Sun, Palette, Check } from '@lucide/vue'
import { NButton, NPopover } from 'naive-ui'
import { ref } from 'vue'
import { accentOptions, type ThemeMode } from '../../theme'
import type { Appearance } from './useAppearance'

defineProps<{ value: Appearance }>()
const emit = defineEmits<{ change: [value: Partial<Appearance>] }>()
const show = ref(false)
const trigger = ref<InstanceType<typeof NButton>>()
function close() {
  show.value = false
  trigger.value?.$el.focus()
}
const modes = [
  { value: 'light' as ThemeMode, label: '浅色', icon: Sun },
  { value: 'dark' as ThemeMode, label: '深色', icon: Moon },
  { value: 'system' as ThemeMode, label: '跟随系统', icon: Monitor },
]
</script>

<template>
  <NPopover
    v-model:show="show"
    trigger="click"
    placement="bottom-end"
    :show-arrow="false"
    :style="{ padding: '20px' }"
  >
    <template #trigger>
      <NButton
        ref="trigger"
        quaternary
        aria-label="外观设置"
        :aria-expanded="show"
        @keydown.esc.stop.prevent="close"
        ><Palette :size="17" />外观</NButton
      >
    </template>
    <section class="appearance-panel" aria-label="主题设置" @keydown.esc.stop.prevent="close">
      <header>
        <h2>外观设置</h2>
        <span>工作台主题</span>
      </header>
      <p id="appearance-mode-label">显示模式</p>
      <div class="appearance-modes" role="group" aria-labelledby="appearance-mode-label">
        <button
          v-for="mode in modes"
          :key="mode.value"
          type="button"
          :aria-pressed="value.mode === mode.value"
          @click="emit('change', { mode: mode.value })"
        >
          <component :is="mode.icon" :size="20" /><span>{{ mode.label }}</span>
        </button>
      </div>
      <p id="appearance-accent-label">主题色</p>
      <div class="appearance-accents" role="group" aria-labelledby="appearance-accent-label">
        <button
          v-for="accent in accentOptions"
          :key="accent.value"
          type="button"
          :aria-label="`${accent.label}主题`"
          :aria-pressed="value.accent === accent.value"
          @click="emit('change', { accent: accent.value })"
        >
          <i :style="{ background: accent.color }"
            ><Check v-if="value.accent === accent.value" :size="16"
          /></i>
          <span>{{ accent.label }}</span>
        </button>
      </div>
      <small>选择自动保存在当前浏览器。</small>
    </section>
  </NPopover>
</template>

<style scoped>
.appearance-panel {
  width: 280px;
}
header {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
header span {
  color: var(--subtle);
  font-size: 11px;
}
p {
  color: var(--muted);
  font-size: 12px;
  margin: 20px 0 10px;
}
.appearance-modes,
.appearance-accents {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 8px;
}
button {
  cursor: pointer;
  font: inherit;
  font-size: 12px;
  color: var(--text-secondary);
  border: 1px solid var(--border);
  background: var(--surface);
  border-radius: 12px;
}
button:hover {
  background: var(--surface-hover);
}
button[aria-pressed='true'] {
  background: var(--accent-soft);
  color: var(--accent);
  border-color: var(--accent-border);
}
.appearance-modes button {
  display: grid;
  justify-items: center;
  gap: 8px;
  padding: 14px 4px;
}
.appearance-accents button {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  padding: 10px 4px;
}
i {
  width: 22px;
  height: 22px;
  display: grid;
  place-items: center;
  border-radius: 50%;
  color: #ffffff;
}
small {
  display: block;
  color: var(--subtle);
  font-size: 11px;
  border-top: 1px solid var(--border);
  padding-top: 14px;
  margin-top: 20px;
}
</style>
