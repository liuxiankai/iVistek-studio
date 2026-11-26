<script setup lang="ts">
import { NFormItem, NInputNumber } from 'naive-ui'
const config = defineModel<Record<string, unknown>>({ required: true })
defineProps<{ disabled: boolean }>()
const regions = [
  { key: 'search', name: '标签搜索区域' },
  { key: 'allowed', name: '允许贴标区域' },
]
const dimensions = [
  { key: 'x', name: '左侧位置' },
  { key: 'y', name: '顶部位置' },
  { key: 'width', name: '宽度' },
  { key: 'height', name: '高度' },
]
function regionValue(key: string, field: string): number {
  // The editor uses two decimal percentage places (four normalized places).
  // Remove binary multiplication tails before handing the value to NInputNumber.
  return Number((Number((config.value[key] as Record<string, number>)[field]) * 100).toFixed(2))
}
function setRegion(key: string, field: string, value: number | null) {
  // A focus/blur without an edit must preserve the stored value, including any
  // higher precision imported configuration that this editor only displays rounded.
  if (value !== null && value !== regionValue(key, field))
    config.value = {
      ...config.value,
      [key]: {
        ...(config.value[key] as Record<string, number>),
        [field]: Number((value / 100).toFixed(4)),
      },
    }
}
function setNumber(key: string, value: number | null) {
  if (value !== null) config.value = { ...config.value, [key]: value }
}
</script>
<template>
  <div class="thresholds">
    <NFormItem label="允许偏转角度（°）"
      ><NInputNumber
        :value="Number(config.angle_tolerance)"
        :disabled="disabled"
        :min="0"
        :max="45"
        :input-props="{ 'aria-label': '允许偏转角度' }"
        @update:value="setNumber('angle_tolerance', $event)"
    /></NFormItem>
    <NFormItem label="中心偏移容差（区域比例）"
      ><NInputNumber
        :value="Number(config.offset_tolerance)"
        :disabled="disabled"
        :min="0"
        :max="0.5"
        :step="0.01"
        :input-props="{ 'aria-label': '中心偏移容差' }"
        @update:value="setNumber('offset_tolerance', $event)"
    /></NFormItem>
  </div>
  <details>
    <summary>检查区域与基准</summary>
    <p>
      区域位置和尺寸以整张图像的百分比表示。搜索区域应覆盖贴偏后的标签，允许区域用于判断贴标位置是否合格。
    </p>
    <div v-for="region in regions" :key="region.key">
      <h4>{{ region.name }}</h4>
      <div class="region">
        <NFormItem v-for="field in dimensions" :key="field.key" :label="`${field.name}（%）`"
          ><NInputNumber
            :value="regionValue(region.key, field.key)"
            :disabled="disabled"
            :min="0"
            :max="100"
            :step="0.1"
            :precision="2"
            :input-props="{ 'aria-label': `${region.name}${field.name}` }"
            @update:value="setRegion(region.key, field.key, $event)"
        /></NFormItem>
      </div>
    </div>
    <div class="thresholds">
      <NFormItem label="基准角度（°）"
        ><NInputNumber
          :value="Number(config.reference_angle)"
          :disabled="disabled"
          :min="-90"
          :max="90"
          @update:value="setNumber('reference_angle', $event)"
      /></NFormItem>
      <NFormItem label="标签最小面积比例"
        ><NInputNumber
          :value="Number(config.min_area_ratio)"
          :disabled="disabled"
          :min="0.001"
          :max="0.999"
          :step="0.01"
          @update:value="setNumber('min_area_ratio', $event)"
      /></NFormItem>
    </div>
  </details>
</template>
<style scoped>
.thresholds {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 16px;
}
.region {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 12px;
}
summary {
  cursor: pointer;
  font-size: 13px;
  margin-bottom: 12px;
}
p {
  font-size: 12px;
  color: var(--muted);
  line-height: 1.7;
}
h4 {
  margin: 16px 0 10px;
}
</style>
