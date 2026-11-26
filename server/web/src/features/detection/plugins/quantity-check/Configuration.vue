<script setup lang="ts">
import { computed } from 'vue'
import { NButton, NFormItem, NInputNumber, NSelect } from 'naive-ui'
import { Plus, Trash2 } from '@lucide/vue'
import type { EditorContext, SceneConfig } from '../contract'
import type { QuantityConfig } from './configuration'

const props = defineProps<{ context: EditorContext; disabled: boolean }>()
const model = defineModel<SceneConfig>({ required: true })
const config = computed(() => model.value as unknown as QuantityConfig)
const options = computed(() =>
  props.context.categories.map((c) => ({
    label: `${c.name}${c.description ? ` · ${c.description}` : ''}`,
    value: c.id,
  })),
)
function add() {
  config.value.rules.push({ category_id: '', minimum: 1, maximum: 1 })
}
</script>
<template>
  <section class="quantity-form" aria-label="数量检查规则">
    <NFormItem label="判定方式"
      ><NSelect
        v-model:value="config.mode"
        :disabled="disabled"
        aria-label="判定方式"
        :options="[
          { label: '持续观察', value: 'continuous' },
          { label: '确认后结束', value: 'until_decision' },
        ]"
    /></NFormItem>
    <p class="hint">
      {{
        config.mode === 'continuous'
          ? '当前判定会随观测变化。停止、换件或到时结束不会自动产生最终通过结论。'
          : '首次连续确认符合或不符合后结束检测。请在目标准备好后启动，避免把尚未放入的目标判为不符合。'
      }}
    </p>
    <div class="rule-heading">
      <span>模型类别</span><span>数量下限</span><span>数量上限</span><span />
    </div>
    <div v-for="(rule, index) in config.rules" :key="index" class="quantity-rule">
      <NSelect
        v-model:value="rule.category_id"
        :options="options"
        :disabled="disabled"
        :aria-label="`数量类别 ${index + 1}`"
        placeholder="选择类别"
      />
      <NInputNumber
        v-model:value="rule.minimum"
        :min="0"
        :max="1000"
        :precision="0"
        :disabled="disabled"
        :input-props="{ 'aria-label': `数量下限 ${index + 1}` }"
      />
      <NInputNumber
        v-model:value="rule.maximum"
        :min="0"
        :max="1000"
        :precision="0"
        :disabled="disabled"
        :input-props="{ 'aria-label': `数量上限 ${index + 1}` }"
      />
      <NButton
        :disabled="disabled || config.rules.length <= 1"
        :aria-label="`删除数量规则 ${index + 1}`"
        @click="config.rules.splice(index, 1)"
        ><Trash2 :size="15"
      /></NButton>
    </div>
    <NButton :disabled="disabled || config.rules.length >= 64" @click="add"
      ><Plus :size="15" />添加数量规则</NButton
    >
    <div class="parameters">
      <NFormItem label="连续确认帧数"
        ><NInputNumber
          v-model:value="config.confirm_frames"
          :min="2"
          :max="30"
          :precision="0"
          :disabled="disabled"
          :input-props="{ 'aria-label': '数量连续确认帧数' }"
      /></NFormItem>
      <NFormItem label="观测间隔上限（秒）"
        ><NInputNumber
          v-model:value="config.max_gap_seconds"
          :min="0.2"
          :max="10"
          :step="0.2"
          :disabled="disabled"
          :input-props="{ 'aria-label': '数量观测间隔上限' }"
      /></NFormItem>
      <NFormItem label="计数置信度"
        ><NInputNumber
          v-model:value="config.confidence"
          :min="0.1"
          :max="1"
          :step="0.05"
          :disabled="disabled"
          :input-props="{ 'aria-label': '计数置信度' }"
      /></NFormItem>
    </div>
    <p class="hint">
      每个类别独立配置范围，0～0
      表示不应出现。未配置类别不影响判定。只统计达到计数置信度的目标框；推理阈值应不高于此值。观测中断或结果截断后重新确认，不累计旧证据。
    </p>
  </section>
</template>
<style scoped>
.quantity-form {
  display: grid;
  gap: 12px;
}
.quantity-rule,
.rule-heading {
  display: grid;
  grid-template-columns: minmax(160px, 1fr) 130px 130px 36px;
  gap: 10px;
  align-items: center;
}
.parameters {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 14px;
}
.hint,
.rule-heading {
  margin: 0;
  font-size: 12px;
  color: var(--muted);
  line-height: 1.7;
}
</style>
