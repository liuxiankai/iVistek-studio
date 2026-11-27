<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { NButton, NInputNumber, NSelect } from 'naive-ui'
import { ChevronsLeft, ChevronLeft, ChevronRight, ChevronsRight } from '@lucide/vue'
const props = withDefaults(
  defineProps<{
    page: number
    pageSize: number
    total: number
    busy?: boolean
    maxPageSize?: number
  }>(),
  { maxPageSize: 100 },
)
const emit = defineEmits<{ change: [page: number]; 'size-change': [size: number] }>()
const pages = computed(() => Math.max(1, Math.ceil(props.total / props.pageSize)))
const target = ref<number | null>(props.page)
watch(
  () => [props.page, props.pageSize, props.total],
  () => {
    target.value = props.page
  },
)
const options = computed(() =>
  [...new Set([12, 20, 24, 48, 50, 100, props.pageSize])]
    .filter((size) => size <= props.maxPageSize)
    .sort((a, b) => a - b)
    .map((size) => ({ label: `${size} 条/页`, value: size })),
)
function jump(value: number | null) {
  if (props.busy || value === null || !Number.isFinite(value)) return
  const next = Math.min(pages.value, Math.max(1, Math.trunc(value)))
  target.value = next
  if (next !== props.page) emit('change', next)
}
function resize(size: number) {
  if (!props.busy && size !== props.pageSize) emit('size-change', size)
}
</script>
<template>
  <div class="pagination" aria-label="分页">
    <span>共 {{ total.toLocaleString() }} 条 · 第 {{ page }} / {{ pages }} 页</span>
    <div class="pagination-controls">
      <NSelect
        class="pagination-size"
        aria-label="每页数量"
        size="small"
        :value="pageSize"
        :options="options"
        :disabled="busy"
        @update:value="resize"
      />
      <div class="pagination-navigation">
        <NButton
          size="small"
          aria-label="第一页"
          title="第一页"
          :disabled="busy || page <= 1"
          @click="jump(1)"
          ><ChevronsLeft :size="16"
        /></NButton>
        <NButton
          size="small"
          aria-label="上一页"
          title="上一页"
          :disabled="busy || page <= 1"
          @click="jump(page - 1)"
          ><ChevronLeft :size="16"
        /></NButton>
        <NButton
          size="small"
          aria-label="下一页"
          title="下一页"
          :disabled="busy || page >= pages"
          @click="jump(page + 1)"
          ><ChevronRight :size="16"
        /></NButton>
        <NButton
          size="small"
          aria-label="最后一页"
          title="最后一页"
          :disabled="busy || page >= pages"
          @click="jump(pages)"
          ><ChevronsRight :size="16"
        /></NButton>
      </div>
      <div class="pagination-jump" @keydown.enter.prevent="jump(target)">
        <span>跳至</span>
        <NInputNumber
          v-model:value="target"
          :input-props="{ 'aria-label': '跳转页码' }"
          size="small"
          :min="1"
          :max="pages"
          :precision="0"
          :show-button="false"
          :disabled="busy || pages <= 1"
        />
        <NButton
          size="small"
          :disabled="busy || target === null || pages <= 1"
          @click="jump(target)"
          >跳转</NButton
        >
      </div>
    </div>
  </div>
</template>
<style scoped>
.pagination {
  flex-wrap: wrap;
}
.pagination-controls {
  align-items: center;
  flex-wrap: wrap;
  margin-left: auto;
}
.pagination-size {
  width: 116px;
}
.pagination-navigation,
.pagination-jump {
  display: flex;
  align-items: center;
  gap: 6px;
}
.pagination-jump .n-input-number {
  width: 76px;
}
</style>
