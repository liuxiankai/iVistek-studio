<script setup lang="ts">
import { computed } from 'vue'
import { NButton, NCheckbox, NInputNumber } from 'naive-ui'
import type { EditorContext, SceneConfig } from '../contract'
import type { PresenceConfig } from './configuration'

const props = defineProps<{ context: EditorContext; disabled: boolean }>()
const model = defineModel<SceneConfig>({ required: true })
const config = computed(() => model.value as unknown as PresenceConfig)
function select(id: string, checked: boolean) {
  if (checked && !config.value.required.some((item) => item.category_id === id))
    config.value.required.push({ category_id: id, quantity: 1 })
  if (!checked)
    config.value.required = config.value.required.filter((item) => item.category_id !== id)
}
function quantity(id: string, count: number | null) {
  const item = config.value.required.find((item) => item.category_id === id)
  if (item) item.quantity = count ?? 0
}
function selectAll() {
  for (const category of props.context.categories) select(category.id, true)
}
</script>
<template>
  <section class="presence-config" aria-label="必装零件清单">
    <p>勾选本方案必须检测到的零件，并填写数量。未勾选的辅助类别不参与漏装判定。</p>
    <div class="actions">
      <NButton
        :disabled="disabled || context.categories.length > 64"
        size="small"
        @click="selectAll"
        >全选类别</NButton
      >
      <NButton :disabled="disabled" size="small" @click="config.required = []">清空选择</NButton>
      <span>已选择 {{ config.required.length }} 个必装类别</span>
    </div>
    <div v-for="category in context.categories" :key="category.id" class="requirement">
      <NCheckbox
        :checked="config.required.some((item) => item.category_id === category.id)"
        :disabled="disabled"
        :aria-label="`必装 ${category.name}`"
        @update:checked="select(category.id, $event)"
      >
        {{ category.name }}<span v-if="category.description"> · {{ category.description }}</span>
      </NCheckbox>
      <NInputNumber
        :value="config.required.find((item) => item.category_id === category.id)?.quantity ?? 1"
        :disabled="disabled || !config.required.some((item) => item.category_id === category.id)"
        :min="1"
        :max="1000"
        :precision="0"
        :input-props="{ 'aria-label': `必装数量 ${category.name}` }"
        @update:value="quantity(category.id, $event)"
      />
    </div>
    <p
      v-if="
        config.required.some(
          (item) => !context.categories.some((category) => category.id === item.category_id),
        )
      "
      role="alert"
    >
      当前清单含有新模型不存在的类别，请清空后重新选择。
    </p>
    <p>
      本轮检测到即保留，移除不撤销。数量取单帧最大值，不把同一零件跨帧重复累加；同类多件需在画面中同时出现。
    </p>
    <p>
      过程中缺件显示“待安装”；正常停止、切换方案或视频结束时，齐全判合格，否则列出漏装项。使用上方置信度阈值过滤识别结果。
    </p>
  </section>
</template>
<style scoped>
.presence-config {
  display: grid;
  gap: 12px;
}
.actions {
  display: flex;
  align-items: center;
  gap: 10px;
}
.requirement {
  display: grid;
  grid-template-columns: 1fr 140px;
  gap: 16px;
  align-items: center;
  padding: 8px 0;
  border-bottom: 1px solid var(--border);
}
p,
.actions span {
  margin: 0;
  color: var(--muted);
  font-size: 12px;
  line-height: 1.7;
}
</style>
