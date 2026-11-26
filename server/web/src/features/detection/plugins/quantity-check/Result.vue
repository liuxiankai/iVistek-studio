<script setup lang="ts">
import { computed } from 'vue'
import type { DetectionResult } from '../../api'
const props = defineProps<{
  scene: DetectionResult['scene']
  historical: boolean
  completed: boolean
}>()
interface Check {
  category_id: string
  name: string
  minimum: number
  maximum: number
  count: number
  matched: boolean
}
const checks = computed(() => props.scene.details?.checks as Check[])
</script>
<template>
  <section class="quantity-result" aria-label="数量检查结果">
    <div class="heading">
      <strong>类别数量</strong
      ><span
        >连续确认 {{ scene.details?.confirm_hits }} / {{ scene.details?.confirm_frames }} 帧</span
      >
    </div>
    <p>{{ scene.message }}</p>
    <table>
      <thead>
        <tr>
          <th>类别</th>
          <th>要求范围</th>
          <th>识别数量</th>
          <th>本帧数量</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="check in checks" :key="check.category_id">
          <td>{{ check.name }}</td>
          <td>{{ check.minimum }}～{{ check.maximum }}</td>
          <td>{{ check.count }}</td>
          <td>{{ check.matched ? '符合范围' : '超出范围' }}</td>
        </tr>
      </tbody>
    </table>
    <p>
      {{
        historical
          ? '历史观测仅属于此会话，不代表当前现场状态。'
          : '本帧数量用于连续确认，不等于安装到位或物理缺件证明。'
      }}
    </p>
  </section>
</template>
<style scoped>
.quantity-result {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 16px;
}
.heading {
  display: flex;
  justify-content: space-between;
  align-items: center;
  color: var(--text);
  font-size: 13px;
}
.heading span,
p {
  font-size: 12px;
  color: var(--muted);
  line-height: 1.7;
}
table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12px;
}
th,
td {
  padding: 10px;
  text-align: left;
  border-bottom: 1px solid var(--border);
}
th {
  background: var(--surface-soft);
  color: var(--muted);
  font-weight: 500;
}
</style>
