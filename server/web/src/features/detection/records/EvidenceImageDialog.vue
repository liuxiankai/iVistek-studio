<script setup lang="ts">
import { ref } from 'vue'
import { NButton, NSwitch } from 'naive-ui'
import { Minus, Plus, RotateCcw } from '@lucide/vue'
import AppDialog from '../../../components/AppDialog.vue'
import DetectionViewer from '../DetectionViewer.vue'
import type { DetectionCategory, DetectionResult } from '../api'

defineProps<{ result: DetectionResult; categories: DetectionCategory[] }>()
const emit = defineEmits<{ close: [] }>()
const zoom = ref(1),
  showBoxes = ref(true)
function change(factor: number) {
  zoom.value = Math.min(8, Math.max(1, zoom.value * factor))
}
function key(event: KeyboardEvent) {
  if (event.key === '+' || event.key === '=') {
    event.preventDefault()
    change(1.25)
  } else if (event.key === '-') {
    event.preventDefault()
    change(0.8)
  } else if (event.key === '0') {
    event.preventDefault()
    zoom.value = 1
  }
}
</script>
<template>
  <AppDialog title="历史画面查看" wide @close="emit('close')">
    <div class="evidence-image-dialog" @keydown="key">
      <div class="image-tools">
        <span>帧 {{ result.sequence }} · {{ result.width }} × {{ result.height }} · 历史快照</span>
        <div>
          <NButton :disabled="zoom <= 1" aria-label="缩小画面" @click="change(0.8)"
            ><Minus :size="16"
          /></NButton>
          <span class="zoom-value">{{ Math.round(zoom * 100) }}%</span>
          <NButton :disabled="zoom >= 8" aria-label="放大画面" @click="change(1.25)"
            ><Plus :size="16"
          /></NButton>
          <NButton @click="zoom = 1"><RotateCcw :size="15" />适应窗口</NButton>
          <label><NSwitch v-model:value="showBoxes" aria-label="显示检测框" />显示检测框</label>
        </div>
      </div>
      <DetectionViewer
        v-model:zoom="zoom"
        :result="result"
        :categories="categories"
        :active="false"
        error=""
        historical
        interactive
        :show-boxes="showBoxes"
      />
      <p>滚轮缩放 · 放大后拖动查看 · + / − 缩放 · 0 适应窗口 · Esc 关闭大图</p>
    </div>
    <footer class="dialog-footer"><NButton @click="emit('close')">关闭大图</NButton></footer>
  </AppDialog>
</template>
<style scoped>
:global(.app-dialog.wide:has(.evidence-image-dialog)) {
  width: min(1920px, calc(100vw - 64px));
}
.evidence-image-dialog {
  padding: 0 24px;
  display: grid;
  gap: 12px;
}
.image-tools,
.image-tools > div,
label {
  display: flex;
  align-items: center;
  gap: 12px;
}
.image-tools {
  justify-content: space-between;
  font-size: 12px;
  color: var(--text-secondary);
}
.zoom-value {
  min-width: 44px;
  text-align: center;
  font-variant-numeric: tabular-nums;
}
.evidence-image-dialog :deep(.detection-viewer) {
  aspect-ratio: auto;
  height: calc(100dvh - 240px);
  max-height: none;
}
p {
  margin: 0;
  color: var(--muted);
  font-size: 12px;
}
</style>
