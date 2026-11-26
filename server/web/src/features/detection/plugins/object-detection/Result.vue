<script setup lang="ts">
import { computed } from 'vue'
import { Check, X } from '@lucide/vue'
import type { DetectionCategory, DetectionResult } from '../../api'

const props = defineProps<{
  scene?: DetectionResult['scene']
  categories: DetectionCategory[]
  historical: boolean
}>()
const items = computed(() =>
  props.categories.map((category) => ({
    id: category.id,
    name: category.description || category.name,
    count: props.scene?.counts[category.id] ?? 0,
  })),
)
</script>
<template>
  <section class="parts-checklist" aria-label="零件检测清单">
    <div class="checklist-heading">
      <strong>零件检测清单</strong
      ><span>{{ items.filter((item) => item.count > 0).length }} / {{ items.length }}</span>
    </div>
    <p>
      {{
        historical
          ? '该记录保存的检测状态'
          : scene
            ? '本轮检测到即保留，移除不撤销'
            : '等待有效检测结果'
      }}
    </p>
    <ul>
      <li v-for="item in items" :key="item.id" :class="{ detected: item.count > 0 }">
        <span>{{ item.name }}</span>
        <span class="part-status" :aria-label="item.count > 0 ? '已检测' : '未检测到'">
          <small>{{ item.count > 0 ? '已检测' : '未检测到' }}</small>
          <Check v-if="item.count > 0" :size="20" :stroke-width="2.5" /><X
            v-else
            :size="20"
            :stroke-width="2"
          />
        </span>
      </li>
    </ul>
  </section>
</template>
<style scoped>
.parts-checklist {
  border: 1px solid var(--border);
  border-radius: 10px;
  overflow: hidden;
  font-size: 13px;
}
.checklist-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 14px 16px 6px;
}
.checklist-heading span,
p {
  color: var(--muted);
  font-size: 12px;
}
p {
  margin: 0;
  padding: 0 16px 12px;
}
ul {
  list-style: none;
  padding: 0;
  margin: 0;
}
li {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  min-height: 44px;
  padding: 10px 16px;
  border-top: 1px solid var(--border);
}
li > span:first-child {
  overflow-wrap: anywhere;
}
.part-status {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
  color: var(--danger, #c43b45);
}
.detected .part-status {
  color: var(--success, #22845c);
}
</style>
