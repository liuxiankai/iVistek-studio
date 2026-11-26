<script setup lang="ts">
import { computed } from 'vue'
import type { DetectionResult } from '../../api'
import { readChecks } from './configuration'
const props = defineProps<{
  scene: DetectionResult['scene']
  completed: boolean
  historical: boolean
}>()
const checks = computed(() => readChecks(props.scene.details?.checks) ?? [])
const final = computed(() => props.completed && props.scene.terminal === true)
const title = computed(() =>
  final.value
    ? props.scene.outcome === 'pass'
      ? '合格 · 必装零件齐全'
      : '漏装 · 必装零件未齐全'
    : props.historical
      ? '已保存的必装零件记录'
      : checks.value.every((item) => item.missing === 0)
        ? '已齐全 · 等待本轮结束'
        : '安装进行中',
)
</script>
<template>
  <section class="presence-result" aria-label="齐套漏装检查结果">
    <strong :class="{ missing: final && scene.outcome === 'fail' }">{{ title }}</strong>
    <table>
      <thead>
        <tr>
          <th>必装零件</th>
          <th>要求数量</th>
          <th>本轮已检测</th>
          <th>状态</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="item in checks" :key="item.category_id">
          <td>{{ item.name }}</td>
          <td>{{ item.required }}</td>
          <td>{{ item.detected }}</td>
          <td :class="{ missing: final && item.missing > 0 }">
            {{
              item.missing === 0
                ? '已齐全'
                : final
                  ? `漏装 ${item.missing}`
                  : historical
                    ? `尚缺 ${item.missing}（记录值）`
                    : `待安装 ${item.missing}`
            }}
          </td>
        </tr>
      </tbody>
    </table>
    <p v-if="!final && historical">此记录尚未形成最终结论，请结合会话状态和结束原因查看。</p>
    <p v-else-if="!final">见过即保留，正常结束时结算本轮；异常中断不作合格判定。</p>
    <p v-else>结论基于本轮已保存的检测结果；漏装项表示本轮未检测到要求数量。</p>
  </section>
</template>
<style scoped>
.presence-result {
  padding: 16px;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--accent-soft);
}
strong {
  color: var(--text);
  font-size: 14px;
}
table {
  width: 100%;
  border-collapse: collapse;
  margin-top: 12px;
  font-size: 12px;
}
th,
td {
  padding: 10px 8px;
  text-align: left;
  border-bottom: 1px solid var(--border);
  color: var(--text-secondary);
}
th {
  font-weight: 500;
}
.missing {
  color: var(--danger);
}
p {
  margin: 12px 0 0;
  font-size: 12px;
  color: var(--muted);
}
</style>
