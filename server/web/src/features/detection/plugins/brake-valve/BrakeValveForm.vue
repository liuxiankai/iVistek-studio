<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { NAlert, NButton, NFormItem, NInput, NInputNumber, NSelect, NPopconfirm } from 'naive-ui'
import { ArrowUp, ArrowDown, Plus, Trash2 } from '@lucide/vue'
import type { DetectionCategory } from '../../api'
import type { AssemblyConfig } from './brakeValve'
import AssemblyPosition from './AssemblyPosition.vue'

const props = defineProps<{
  categories: DetectionCategory[]
  stationId: string
  sourceId: string
  disabled?: boolean
}>()
const config = defineModel<AssemblyConfig>({ required: true })
const selected = ref(config.value.parts[0]?.id ?? '')
const current = computed(() => config.value.parts.find((part) => part.id === selected.value))
const categories = computed(() =>
  props.categories.map((item) => ({
    label: `${item.name}${item.description ? ` · ${item.description}` : ''}`,
    value: item.id,
  })),
)
const parts = computed(() =>
  config.value.parts.map((item) => ({ label: item.name || '未命名零件', value: item.id })),
)
function addPart() {
  const id = crypto.randomUUID().replaceAll('-', '')
  config.value.parts.push({
    id,
    name: `零件 ${config.value.parts.length + 1}`,
    category_id: '',
    box: [0, 0, 0, 0],
    empty_category_id: null,
  })
  selected.value = id
}
function removePart() {
  const id = selected.value
  config.value.parts = config.value.parts.filter((part) => part.id !== id)
  for (const step of config.value.steps) step.required = step.required.filter((item) => item !== id)
  config.value.covers = config.value.covers.filter(
    (edge) => edge.covering !== id && edge.covered !== id,
  )
  selected.value = config.value.parts[0]?.id ?? ''
}
function setBox(id: string, box: [number, number, number, number]) {
  const part = config.value.parts.find((item) => item.id === id)
  if (part) part.box = box.map((value) => Math.round(value * 1000000) / 1000000) as typeof box
}
function coordinate(index: number, value: number | null) {
  if (current.value && value !== null) current.value.box[index] = value / 100
}
function addStep() {
  config.value.steps.push({
    id: crypto.randomUUID().replaceAll('-', ''),
    name: `步骤 ${config.value.steps.length + 1}`,
    required: [],
    forbidden: [],
    timeout_seconds: 30,
  })
}
function move(index: number, direction: number) {
  const step = config.value.steps.splice(index, 1)[0]
  if (step) config.value.steps.splice(index + direction, 0, step)
}
watch(
  () => config.value.parts.length,
  () => {
    if (!config.value.parts.some((item) => item.id === selected.value))
      selected.value = config.value.parts[0]?.id ?? ''
  },
)
</script>
<template>
  <div class="assembly-form">
    <NAlert type="info" :show-icon="false"
      >一次会话检查一件产品，按步骤自动推进。先装零件须直接确认，后装覆盖件只能保留已有证据。</NAlert
    >
    <NFormItem label="判定方式"
      ><NSelect
        v-model:value="config.mode"
        :disabled="disabled"
        aria-label="装配判定方式"
        :options="[
          { label: '判定后结束', value: 'until_decision' },
          { label: '持续检查', value: 'continuous' },
        ]"
    /></NFormItem>
    <p>
      {{
        config.mode === 'continuous'
          ? '全部步骤达成后继续复核，当前通过可以撤销；不符合也可在重新确认后恢复。停止、换件或到时结束不产生最终通过。'
          : '全部步骤通过、禁止类别连续出现或步骤超时后结束。下一件产品需重新启动检测。'
      }}
    </p>
    <div class="section-title">
      <h4>零件与安装位置</h4>
      <NButton size="small" :disabled="disabled || config.parts.length >= 32" @click="addPart"
        ><Plus :size="14" />添加零件</NButton
      >
    </div>
    <p>同类别的多个零件需分别添加并标定位置。选择参考画面后，用鼠标框出零件安装完成时的目标框。</p>
    <div v-if="config.parts.length" class="part-selector">
      <NSelect
        v-model:value="selected"
        :options="parts"
        aria-label="选择配置零件"
        :disabled="disabled"
      /><NPopconfirm @positive-click="removePart"
        ><template #trigger
          ><NButton :disabled="disabled" aria-label="删除配置零件"
            ><Trash2 :size="15" /></NButton></template
        >同时移除步骤及覆盖关系中对此零件的引用？</NPopconfirm
      >
    </div>
    <template v-if="current">
      <div class="two-columns">
        <NFormItem label="零件名称"
          ><NInput
            v-model:value="current.name"
            :maxlength="60"
            :input-props="{ 'aria-label': '零件名称' }"
        /></NFormItem>
        <NFormItem label="模型类别"
          ><NSelect
            v-model:value="current.category_id"
            :options="categories"
            filterable
            aria-label="零件模型类别"
        /></NFormItem>
      </div>
      <AssemblyPosition
        :parts="config.parts"
        :selected="selected"
        :station-id="stationId"
        :source-id="sourceId"
        :disabled="disabled"
        @box="setBox"
      />
      <div class="coordinates">
        <NFormItem
          v-for="(label, index) in ['左侧位置', '顶部位置', '宽度', '高度']"
          :key="label"
          :label="`${label}（%）`"
          ><NInputNumber
            :value="Math.round((current.box[index] ?? 0) * 10000) / 100"
            :min="0"
            :max="100"
            :precision="2"
            :input-props="{ 'aria-label': `安装位置${label}` }"
            @update:value="coordinate(index, $event)"
        /></NFormItem>
      </div>
      <NFormItem label="空位类别（可选）"
        ><NSelect
          v-model:value="current.empty_category_id"
          :options="categories"
          clearable
          filterable
          aria-label="空位类别"
          placeholder="模型能识别该位置为空时再配置"
      /></NFormItem>
      <p>空位类别是模型实际训练过的“未安装”类别；未检出零件本身不等于确认空位。</p>
    </template>
    <div class="section-title">
      <h4>安装步骤</h4>
      <NButton size="small" :disabled="disabled || config.steps.length >= 20" @click="addStep"
        ><Plus :size="14" />添加步骤</NButton
      >
    </div>
    <div v-for="(step, index) in config.steps" :key="step.id" class="step-card">
      <div class="step-heading">
        <strong>步骤 {{ index + 1 }}</strong>
        <div>
          <NButton
            size="tiny"
            :disabled="disabled || index === 0"
            :aria-label="`上移步骤 ${index + 1}`"
            @click="move(index, -1)"
            ><ArrowUp :size="13" /></NButton
          ><NButton
            size="tiny"
            :disabled="disabled || index === config.steps.length - 1"
            :aria-label="`下移步骤 ${index + 1}`"
            @click="move(index, 1)"
            ><ArrowDown :size="13" /></NButton
          ><NPopconfirm @positive-click="config.steps.splice(index, 1)"
            ><template #trigger
              ><NButton size="tiny" :disabled="disabled" :aria-label="`删除步骤 ${index + 1}`"
                ><Trash2 :size="13" /></NButton></template
            >删除这个步骤？其零件需重新分配步骤。</NPopconfirm
          >
        </div>
      </div>
      <div class="two-columns">
        <NFormItem label="步骤名称"
          ><NInput
            v-model:value="step.name"
            :maxlength="60"
            :input-props="{ 'aria-label': `步骤 ${index + 1} 名称` }" /></NFormItem
        ><NFormItem label="步骤时限（秒）"
          ><NInputNumber
            v-model:value="step.timeout_seconds"
            :min="5"
            :max="600"
            :precision="0"
            :input-props="{ 'aria-label': `步骤 ${index + 1} 时限` }"
        /></NFormItem>
      </div>
      <NFormItem label="本步骤新增的必装零件"
        ><NSelect
          v-model:value="step.required"
          multiple
          :options="parts"
          :aria-label="`步骤 ${index + 1} 必装零件`"
      /></NFormItem>
      <NFormItem label="本步骤禁止出现的类别（可选）"
        ><NSelect
          v-model:value="step.forbidden"
          multiple
          :options="categories"
          :aria-label="`步骤 ${index + 1} 禁止类别`"
      /></NFormItem>
    </div>
    <div class="section-title">
      <h4>覆盖关系</h4>
      <NButton
        size="small"
        :disabled="disabled || config.covers.length >= 64"
        @click="config.covers.push({ covering: '', covered: '' })"
        ><Plus :size="14" />添加覆盖关系</NButton
      >
    </div>
    <p>
      后装零件可覆盖先装零件。每个零件独立累计直接确认；先装零件须已确认，且实际位置足够重叠。空位确认会撤销该零件及内部证据，重新看到盖板不能恢复内部证据。
    </p>
    <div v-for="(edge, index) in config.covers" :key="index" class="cover-row">
      <NSelect
        v-model:value="edge.covering"
        :options="parts"
        placeholder="后装的覆盖件"
        :aria-label="`覆盖关系 ${index + 1} 覆盖件`"
      /><span>覆盖</span
      ><NSelect
        v-model:value="edge.covered"
        :options="parts"
        placeholder="先装的被覆盖件"
        :aria-label="`覆盖关系 ${index + 1} 被覆盖件`"
      /><NButton :aria-label="`删除覆盖关系 ${index + 1}`" @click="config.covers.splice(index, 1)"
        ><Trash2 :size="14"
      /></NButton>
    </div>
    <div class="two-columns">
      <NFormItem label="连续确认帧数"
        ><NInputNumber
          v-model:value="config.confirm_frames"
          :min="2"
          :max="30"
          :precision="0"
          :input-props="{ 'aria-label': '连续确认帧数' }" /></NFormItem
      ><NFormItem label="零件确认置信度"
        ><NInputNumber
          v-model:value="config.confidence"
          :min="0.1"
          :max="1"
          :step="0.05"
          :input-props="{ 'aria-label': '零件确认置信度' }"
      /></NFormItem>
    </div>
    <details>
      <summary>位置匹配与帧间隔</summary>
      <div class="three-columns">
        <NFormItem label="安装框匹配阈值"
          ><NInputNumber
            v-model:value="config.position_iou"
            :min="0.3"
            :max="0.95"
            :step="0.05" /></NFormItem
        ><NFormItem label="覆盖面积比例"
          ><NInputNumber
            v-model:value="config.cover_fraction"
            :min="0.3"
            :max="1"
            :step="0.05" /></NFormItem
        ><NFormItem label="连续帧最大间隔（秒）"
          ><NInputNumber v-model:value="config.max_gap_seconds" :min="0.2" :max="10" :step="0.2"
        /></NFormItem>
      </div>
      <p>
        超过帧间隔或推理结果不完整时撤销安装历史，内部零件需重新直接确认；连续确认指实际完成推理的帧。持续检查曾经通过后失去支持时，按最后步骤时限重新等待复核。安装框匹配阈值越高，对位置和大小的要求越严格。
      </p>
    </details>
  </div>
</template>
<style scoped>
.assembly-form {
  display: grid;
  gap: 14px;
  border: 1px solid var(--border);
  background: var(--surface-soft);
  padding: 18px;
  border-radius: 8px;
}
.section-title,
.step-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.section-title {
  padding-top: 8px;
}
h4 {
  margin: 0;
  font-size: 13px;
  color: var(--text);
}
p {
  margin: 0;
  color: var(--muted);
  font-size: 11px;
  line-height: 1.7;
}
.part-selector,
.cover-row {
  display: flex;
  align-items: center;
  gap: 10px;
}
.two-columns {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 16px;
}
.coordinates {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 10px;
}
.three-columns {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 10px;
  margin-top: 14px;
}
.step-card {
  border: 1px solid var(--border);
  border-radius: 6px;
  padding: 14px;
  background: var(--surface);
}
.step-heading {
  margin-bottom: 14px;
  font-size: 12px;
}
.step-heading > div {
  display: flex;
  gap: 5px;
}
.cover-row > span {
  flex-shrink: 0;
  font-size: 12px;
  color: var(--muted);
}
summary {
  cursor: pointer;
  font-size: 12px;
  color: var(--muted);
}
</style>
