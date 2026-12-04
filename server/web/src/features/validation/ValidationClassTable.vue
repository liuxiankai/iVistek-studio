<script setup lang="ts">
import { computed, ref } from 'vue'
import { categoryLabel } from '../projects/api'
import { percent, type ValidationRun } from './api'

const props = defineProps<{ run: ValidationRun; category: string | null; kind: string }>()
type Issue = 'false_positive' | 'false_negative'
const emit = defineEmits<{ inspect: [category: string | null, kind: Issue] }>()
const rates = ref(false)
const rows = computed(() => [
  { id: null, name: '全部类别', description: '', ...props.run.report },
  ...[...props.run.report.categories].sort((a, b) => b.fp + b.fn - (a.fp + a.fn)),
])
const columns = [
  { key: 'fp', kind: 'false_positive', name: '误检' },
  { key: 'fn', kind: 'false_negative', name: '漏检' },
] as const
</script>
<template>
  <section class="class-panel" aria-label="各类别表现">
    <header>
      <h3>各类别表现</h3>
      <div class="switcher" role="group" aria-label="类别统计视图">
        <button type="button" :aria-pressed="!rates" @click="rates = false">目标数</button>
        <button type="button" :aria-pressed="rates" @click="rates = true">指标</button>
      </div>
    </header>
    <div class="class-scroll">
      <table>
        <thead>
          <tr>
            <th scope="col">类别</th>
            <template v-if="rates"
              ><th>精确率</th>
              <th>召回率</th></template
            ><template v-else
              ><th>正确</th>
              <th>误检</th>
              <th>漏检</th></template
            >
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in rows" :key="row.id ?? 'all'" :class="{ current: row.id === category }">
            <th scope="row" :title="categoryLabel(row)">
              {{ row.description || row.name }}<small v-if="row.description">{{ row.name }}</small>
            </th>
            <template v-if="rates"
              ><td>{{ percent(row.precision) }}</td>
              <td>{{ percent(row.recall) }}</td></template
            >
            <template v-else>
              <td>{{ row.tp }}</td>
              <td v-for="col in columns" :key="col.key">
                <button
                  v-if="row[col.key]"
                  type="button"
                  class="count-link"
                  :class="col.key"
                  :aria-label="`查看${row.description || row.name}的${col.name}图片`"
                  :aria-pressed="row.id === category && kind === col.kind"
                  @click="emit('inspect', row.id, col.kind)"
                >
                  {{ row[col.key] }}
                </button>
                <span v-else class="zero">0</span>
              </td>
            </template>
          </tr>
        </tbody>
      </table>
    </div>
  </section>
</template>
<style scoped>
.class-panel {
  border: 1px solid var(--border);
  border-radius: 9px;
  overflow: hidden;
  min-width: 0;
  background: var(--surface);
}
header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 12px;
  gap: 8px;
}
h3 {
  margin: 0;
  font-size: 14px;
}
.switcher {
  display: flex;
  background: var(--surface-soft);
  padding: 2px;
  border-radius: 6px;
}
button {
  font: inherit;
  cursor: pointer;
}
.switcher button {
  border: 0;
  border-radius: 4px;
  background: transparent;
  padding: 3px 7px;
  font-size: 12px;
  color: var(--muted);
}
.switcher button[aria-pressed='true'] {
  background: var(--surface);
  color: var(--text);
  box-shadow: 0 1px 3px var(--border);
}
.class-scroll {
  max-height: 560px;
  overflow: auto;
}
table {
  width: 100%;
  border-collapse: separate;
  border-spacing: 0;
  font-size: 13px;
  font-variant-numeric: tabular-nums;
}
thead th {
  position: sticky;
  top: 0;
  background: var(--surface-soft);
  color: var(--muted);
  z-index: 1;
  font-size: 12px;
}
th,
td {
  padding: 7px 5px;
  border-top: 1px solid var(--border);
  text-align: center;
}
th:first-child {
  text-align: left;
  padding-left: 12px;
}
tbody th {
  font-weight: 500;
  overflow-wrap: anywhere;
}
tbody small {
  display: block;
  color: var(--muted);
  font-size: 11px;
}
.current {
  background: var(--accent-soft);
}
.count-link {
  min-width: 30px;
  border: 1px solid transparent;
  background: transparent;
  border-radius: 5px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  text-decoration: underline;
  text-underline-offset: 3px;
}
.count-link.fp {
  color: var(--danger);
}
.count-link.fn {
  color: var(--warning);
}
.count-link:hover,
.count-link[aria-pressed='true'] {
  background: var(--surface);
  border-color: currentColor;
}
.zero {
  color: var(--muted);
}
</style>
