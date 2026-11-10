<script setup lang="ts">
import { computed } from 'vue'
import { ScanLine } from '@lucide/vue'
import type { DetectionCategory, DetectionResult } from './api'
const props = defineProps<{
  result: DetectionResult | null
  categories: DetectionCategory[]
  active: boolean
  error: string
  historical?: boolean
}>()
const fontSize = computed(() =>
  props.result ? Math.max(props.result.width, props.result.height) / 55 : 18,
)
function category(id: string) {
  return props.categories.find((item) => item.id === id)
}
</script>
<template>
  <div class="detection-viewer">
    <svg
      v-if="result?.jpeg_base64"
      :viewBox="`0 0 ${result.width} ${result.height}`"
      role="img"
      :aria-label="historical ? '历史检测关键画面' : '实时检测结果画面'"
    >
      <image
        :href="`data:image/jpeg;base64,${result.jpeg_base64}`"
        :width="result.width"
        :height="result.height"
      />
      <g v-for="(box, index) in result.detections" :key="index" data-detection-box>
        <rect
          :x="box.x * result.width"
          :y="box.y * result.height"
          :width="box.width * result.width"
          :height="box.height * result.height"
          fill="none"
          :stroke="category(box.category_id)?.color ?? '#5ba0ff'"
          stroke-width="2"
          vector-effect="non-scaling-stroke"
        />
        <text
          :x="box.x * result.width + 3"
          :y="Math.max(fontSize, box.y * result.height - 5)"
          :font-size="fontSize"
          :fill="category(box.category_id)?.color ?? '#5ba0ff'"
          stroke="#172130"
          :stroke-width="fontSize / 8"
          paint-order="stroke"
          font-weight="600"
        >
          {{ category(box.category_id)?.description || category(box.category_id)?.name }}
          {{ (box.confidence * 100).toFixed(0) }}%
        </text>
      </g>
    </svg>
    <div v-else class="viewer-placeholder">
      <ScanLine :size="42" :stroke-width="1.2" /><strong>{{
        historical ? '未保存关键画面' : active ? '等待新的检测结果' : '检测画面'
      }}</strong
      ><span>{{
        error ||
        (historical
          ? '此记录只保留结构化结果，无法补回当时画面。'
          : active
            ? '准备模型或等待工位画面。过期结果不会作为实时画面显示。'
            : '选择应用并启动检测，查看目标框和类别数量。')
      }}</span>
    </div>
  </div>
</template>
<style scoped>
.detection-viewer {
  display: flex;
  align-items: center;
  justify-content: center;
  background: #18212f;
  border-radius: 8px;
  aspect-ratio: 16/9;
  max-height: 530px;
  overflow: hidden;
}
.detection-viewer > svg {
  width: 100%;
  height: 100%;
}
.viewer-placeholder {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 14px;
  color: #a3b2c4;
  padding: 24px;
  text-align: center;
}
.viewer-placeholder strong {
  font-size: 16px;
  color: #e0e8f1;
  font-weight: 500;
}
.viewer-placeholder span {
  font-size: 12px;
}
</style>
