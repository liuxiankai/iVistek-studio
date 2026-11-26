<script setup lang="ts">
import { ref, watch } from 'vue'
import { NButton, NInput } from 'naive-ui'
import { Plus, Trash2 } from '@lucide/vue'

const props = defineProps<{ modelValue: Record<string, string>; disabled?: boolean }>()
const emit = defineEmits<{
  'update:modelValue': [value: Record<string, string>]
  valid: [value: boolean]
}>()
const rows = ref(
  Object.entries(props.modelValue).map(([key, value]) => ({ id: crypto.randomUUID(), key, value })),
)
const error = ref('')
function add() {
  rows.value.push({ id: crypto.randomUUID(), key: '', value: '' })
}
watch(
  rows,
  () => {
    const keys = rows.value.map((row) => row.key)
    error.value = rows.value.some(
      (row) =>
        !/^[A-Za-z][A-Za-z0-9_.-]{0,59}$/.test(row.key) ||
        !row.value.trim() ||
        Array.from(row.value).some((char) => char.charCodeAt(0) < 32 || char.charCodeAt(0) === 127),
    )
      ? '属性名使用英文开头的编号，属性值不能为空。'
      : new Set(keys).size !== keys.length
        ? '属性名不能重复。'
        : ''
    emit('valid', !error.value)
    if (!error.value)
      emit(
        'update:modelValue',
        Object.fromEntries(rows.value.map((row) => [row.key, row.value.trim()])),
      )
  },
  { deep: true, immediate: true },
)
</script>
<template>
  <div class="attributes">
    <div v-for="(row, index) in rows" :key="row.id" class="attribute-row">
      <NInput
        v-model:value="row.key"
        :disabled="disabled"
        :maxlength="60"
        placeholder="属性名，例如 product_type"
        :input-props="{ 'aria-label': `属性 ${index + 1} 名称` }"
      />
      <NInput
        v-model:value="row.value"
        :disabled="disabled"
        :maxlength="100"
        placeholder="需要匹配的值"
        :input-props="{ 'aria-label': `属性 ${index + 1} 值` }"
      />
      <NButton
        :disabled="disabled"
        :aria-label="`删除属性 ${index + 1}`"
        @click="rows.splice(index, 1)"
        ><Trash2 :size="15"
      /></NButton>
    </div>
    <small v-if="error" role="alert">{{ error }}</small>
    <NButton size="small" :disabled="disabled || rows.length >= 16" @click="add"
      ><Plus :size="14" />添加业务属性</NButton
    >
  </div>
</template>
<style scoped>
.attributes {
  display: grid;
  gap: 8px;
  width: 100%;
}
.attribute-row {
  display: grid;
  grid-template-columns: 1fr 1fr auto;
  gap: 8px;
}
.attributes > .n-button {
  justify-self: start;
}
small {
  color: var(--warning);
}
</style>
