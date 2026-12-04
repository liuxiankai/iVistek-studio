<script setup lang="ts">
export interface DataReference {
  kind: string
  id: string
  name: string
  label: string
  href: string
  state: string
  via_id: string
  via_name: string
}
defineProps<{ items: DataReference[] }>()
const emit = defineEmits<{ navigate: [] }>()
const states: Record<string, string> = {
  queued: '排队中',
  running: '执行中',
  preparing: '准备中',
  transferring: '传输中',
  collecting: '接收结果中',
  cancelling: '取消中',
  cancelled: '已取消',
  succeeded: '已完成',
  failed: '失败',
  interrupted: '已中断',
  partial: '部分完成',
}
</script>
<template>
  <ul class="reference-list">
    <li v-for="item in items" :key="`${item.kind}:${item.id}`">
      <RouterLink v-if="item.href" :to="item.href" @click="emit('navigate')"
        >{{ item.label }}：{{ item.name }}</RouterLink
      >
      <span v-else>{{ item.label }}：{{ item.name }}</span>
      <span v-if="item.state"> · {{ states[item.state] ?? item.state }}</span>
      <div v-if="item.via_name" class="muted">
        通过数据集「{{ item.via_name }}」间接引用；保留其版本快照以便追溯。
      </div>
    </li>
  </ul>
</template>
<style scoped>
.reference-list {
  margin: 12px 0;
  padding-left: 20px;
  overflow-wrap: anywhere;
}
.reference-list li {
  margin: 8px 0;
}
</style>
