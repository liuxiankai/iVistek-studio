<script setup lang="ts">
import { NButton } from 'naive-ui'
import { ChevronLeft, ChevronRight } from '@lucide/vue'
defineProps<{ page: number; pageSize: number; total: number; busy?: boolean }>()
const emit = defineEmits<{ change: [page: number] }>()
</script>
<template>
  <div class="pagination" aria-label="分页">
    <span
      >共 {{ total.toLocaleString() }} 条 · 第 {{ page }} /
      {{ Math.max(1, Math.ceil(total / pageSize)) }} 页</span
    >
    <div>
      <NButton
        size="small"
        aria-label="上一页"
        :disabled="busy || page <= 1"
        @click="emit('change', page - 1)"
      >
        <ChevronLeft :size="16" /></NButton
      ><NButton
        size="small"
        aria-label="下一页"
        :disabled="busy || page * pageSize >= total"
        @click="emit('change', page + 1)"
      >
        <ChevronRight :size="16" />
      </NButton>
    </div>
  </div>
</template>
