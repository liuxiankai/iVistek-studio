<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { TrainingTask } from './api'
const props = defineProps<{ task: TrainingTask }>()
const history = computed(() => props.task.evidence?.history ?? [])
const cursor = ref(0)
watch(
  () => [props.task.id, history.value.length],
  () => {
    cursor.value = Math.max(0, history.value.length - 1)
  },
  { immediate: true },
)
const selected = computed(() => history.value[cursor.value])
const best = computed(() => props.task.evidence?.best_epoch)
const complete = computed(
  () =>
    history.value.length === props.task.epoch &&
    history.value.every((item, i) => item.epoch === i + 1),
)
const groups = [
  {
    title: '验证表现',
    ratio: true,
    series: [
      { key: 'metrics/mAP50(B)', label: 'mAP50', color: '#2563eb' },
      { key: 'metrics/mAP50-95(B)', label: 'mAP50–95', color: '#7c3aed' },
      { key: 'metrics/precision(B)', label: '精确率', color: '#0891b2' },
      { key: 'metrics/recall(B)', label: '召回率', color: '#d97706' },
    ],
  },
  {
    title: '训练与验证损失',
    ratio: false,
    series: [
      { key: 'train/box_loss', label: '训练框损失', color: '#2563eb' },
      { key: 'val/box_loss', label: '验证框损失', color: '#7c3aed' },
      { key: 'train/cls_loss', label: '训练类别损失', color: '#0891b2' },
      { key: 'val/cls_loss', label: '验证类别损失', color: '#d97706' },
    ],
  },
]
const charts = computed(() =>
  groups.map((group) => {
    const values = history.value.flatMap((row) =>
      group.series.map((s) => row.metrics[s.key]).filter((v): v is number => v !== undefined),
    )
    const max = group.ratio ? 1 : Math.max(0.01, ...values)
    return {
      ...group,
      max,
      lines: group.series.map((series) => {
        let previous = -1
        const path = history.value
          .map((row) => {
            const value = row.metrics[series.key]
            if (value === undefined) {
              previous = -1
              return ''
            }
            const command = previous === row.epoch - 1 ? 'L' : 'M'
            previous = row.epoch
            return `${command}${x(row.epoch)},${200 - (value / max) * 175}`
          })
          .join(' ')
        return { ...series, path }
      }),
    }
  }),
)
function x(epoch: number) {
  return 45 + ((epoch - 1) / Math.max(1, props.task.epoch - 1)) * 465
}
function value(number: number | undefined, ratio = false) {
  return number === undefined
    ? '未记录'
    : ratio
      ? `${(number * 100).toFixed(2)}%`
      : number.toFixed(4)
}
const runtimeLabels: Record<string, string> = {
  ultralytics: 'Ultralytics',
  torch: 'PyTorch',
  cuda: 'CUDA',
  device: '实际设备',
  device_name: '设备名称',
  amp: '实际混合精度',
  workers: '实际加载进程',
  batch: '实际批大小',
  image_size: '输入尺寸',
  seed: '随机种子',
  cache_requested: '请求图片缓存',
  initial_sha256: '初始权重指纹',
  validation_revision: '训练验证口径',
  nms_iou: 'NMS IoU',
  max_det: '预测数量上限',
  patience: '早停等待轮数（0 为关闭）',
}
</script>
<template>
  <section class="history" aria-label="训练历史">
    <header>
      <div>
        <h4>训练过程</h4>
        <p>逐轮记录保留原始结果，最佳模型的最终验证不会覆盖曲线。</p>
      </div>
      <span v-if="history.length" class="history-count">已记录 {{ history.length }} 轮</span>
    </header>
    <div v-if="!history.length" class="empty-history">
      <strong>{{ task.epoch ? '此任务没有记录逐轮历史' : '等待第一轮训练完成' }}</strong>
      <p>
        {{
          task.epoch
            ? '保留现有最终指标；历史曲线和最佳轮次无法从最终分数还原。'
            : '新训练每轮完成后更新曲线，刷新页面或重启平台后仍可查看。'
        }}
      </p>
    </div>
    <template v-else>
      <div class="history-summary">
        <span
          >最佳权重轮次 <strong>{{ best ? `第 ${best} 轮` : '未记录' }}</strong></span
        ><span
          >已记录训练用时
          <strong>{{ ((history.at(-1)?.elapsed_seconds ?? 0) / 60).toFixed(1) }} 分钟</strong></span
        ><span
          >记录完整性 <strong>{{ complete ? '连续完整' : '部分轮次缺失' }}</strong></span
        >
      </div>
      <div class="charts">
        <article v-for="chart in charts" :key="chart.title">
          <h5>{{ chart.title }}</h5>
          <svg viewBox="0 0 540 230" role="img" :aria-label="chart.title + '曲线'">
            <title>{{ chart.title }}，共 {{ history.length }} 轮。可用下方轮次选择查看数值。</title>
            <g v-for="tick in [0, 0.5, 1]" :key="tick">
              <line
                x1="45"
                x2="510"
                :y1="200 - tick * 175"
                :y2="200 - tick * 175"
                stroke="var(--border)"
              />
              <text x="36" :y="204 - tick * 175" text-anchor="end">
                {{ (tick * chart.max * (chart.ratio ? 100 : 1)).toFixed(chart.ratio ? 0 : 2)
                }}{{ chart.ratio ? '%' : '' }}
              </text>
            </g>
            <line
              v-if="best"
              :x1="x(best)"
              :x2="x(best)"
              y1="25"
              y2="200"
              stroke="var(--muted)"
              stroke-dasharray="4 4"
            />
            <path
              v-for="line in chart.lines"
              :key="line.key"
              :d="line.path"
              :stroke="line.color"
              fill="none"
              stroke-width="2"
            />
            <template v-if="selected">
              <line
                :x1="x(selected.epoch)"
                :x2="x(selected.epoch)"
                y1="25"
                y2="200"
                stroke="var(--border)"
              />
              <template v-for="line in chart.lines" :key="line.key">
                <circle
                  v-if="selected.metrics[line.key] !== undefined"
                  :cx="x(selected.epoch)"
                  :cy="200 - (selected.metrics[line.key]! / chart.max) * 175"
                  r="3.5"
                  :fill="line.color"
                />
              </template>
            </template>
            <text x="45" y="221">第 1 轮</text>
            <text x="510" y="221" text-anchor="end">第 {{ task.epoch }} 轮</text>
          </svg>
          <div class="legend">
            <span v-for="line in chart.lines" :key="line.key"
              ><i :style="{ background: line.color }" />{{ line.label }}
              <b>{{ value(selected?.metrics[line.key], chart.ratio) }}</b></span
            >
          </div>
        </article>
      </div>
      <label class="epoch-picker"
        ><strong>查看第 {{ selected?.epoch }} 轮</strong
        ><input
          v-model.number="cursor"
          aria-label="查看训练轮次"
          type="range"
          min="0"
          :max="history.length - 1"
        /><span>虚线标记最佳权重轮次</span></label
      >
      <details v-if="selected">
        <summary>第 {{ selected.epoch }} 轮全部指标与学习率</summary>
        <dl class="runtime">
          <template v-for="(number, key) in selected.metrics" :key="key"
            ><dt>{{ key }}</dt>
            <dd>{{ value(number) }}</dd></template
          >
        </dl>
      </details>
    </template>
    <details>
      <summary>实际运行配置与版本</summary>
      <p v-if="!Object.keys(task.evidence?.runtime ?? {}).length" class="muted">
        此任务尚未记录运行环境，不能据此确认与其他训练的执行条件相同。
      </p>
      <dl v-else class="runtime">
        <template v-for="(text, key) in task.evidence?.runtime" :key="key"
          ><dt>{{ runtimeLabels[key] ?? key }}</dt>
          <dd>{{ text || '未记录' }}</dd></template
        >
      </dl>
    </details>
  </section>
</template>
<style scoped>
.history {
  margin: 22px 0;
  border-top: 1px solid var(--border);
  padding-top: 20px;
}
header {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
h4,
h5 {
  margin: 0;
}
header p,
.empty-history p {
  color: var(--muted);
  font-size: 12px;
  margin: 6px 0 0;
}
.history-count {
  color: var(--muted);
  font-size: 12px;
}
.empty-history {
  padding: 28px;
  margin-top: 16px;
  background: var(--surface-variant);
  border-radius: 8px;
}
.history-summary {
  display: flex;
  gap: 32px;
  margin: 20px 0;
  color: var(--muted);
  font-size: 12px;
}
.history-summary strong {
  color: var(--text);
  margin-left: 8px;
}
.charts {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
}
.charts article {
  padding: 16px;
  border: 1px solid var(--border);
  border-radius: 8px;
}
.charts svg {
  width: 100%;
  display: block;
  margin-top: 10px;
}
.charts text {
  fill: var(--muted);
  font-size: 10px;
}
.legend {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
  font-size: 11px;
}
.legend span {
  display: flex;
  align-items: center;
  gap: 5px;
}
.legend i {
  width: 8px;
  height: 8px;
  border-radius: 50%;
}
.legend b {
  margin-left: auto;
  font-weight: 500;
}
.epoch-picker {
  display: flex;
  gap: 18px;
  align-items: center;
  padding: 18px 0;
  font-size: 12px;
}
.epoch-picker input {
  flex: 1;
  accent-color: var(--accent);
}
.epoch-picker span {
  color: var(--muted);
}
details {
  margin-top: 14px;
  font-size: 12px;
}
summary {
  cursor: pointer;
}
.runtime {
  display: grid;
  grid-template-columns: 180px 1fr;
  gap: 9px 16px;
}
.runtime dt {
  color: var(--muted);
}
.runtime dd {
  margin: 0;
  overflow-wrap: anywhere;
}
</style>
