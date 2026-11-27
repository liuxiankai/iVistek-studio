<script setup lang="ts">
import { NButton, NAlert, NTag } from 'naive-ui'
import { computed } from 'vue'
import { type Action, states } from './api'
const props = defineProps<{ action: Action; busy: boolean }>()
defineEmits<{
  decide: [action: string, decision: 'confirm' | 'reject']
  cancel: [action: string]
}>()
const labels: Record<string, string> = {
  name: '任务名称',
  description: '说明',
  dataset_id: '数据集编号',
  model_id: '模型编号',
  base_model_id: '初始模型编号',
  preset: '预训练权重',
  epochs: '训练轮数',
  image_size: '输入尺寸',
  batch: '批量大小',
  device: '运行设备',
  seed: '随机种子',
  workers: '数据加载进程',
  amp: '混合精度',
  image_cache: '图片缓存',
  split: '验证集合',
  confidence: '置信度阈值',
  match_iou: '匹配 IoU',
  base_version_id: '基础数据集编号',
  batch_ids: '导入批次',
  train_percent: '训练集比例 (%)',
  val_percent: '验证集比例 (%)',
  test_percent: '测试集比例 (%)',
}
const parameters = computed(() =>
  Object.entries(props.action.preview.parameters).filter(
    ([key]) => !['image_ids', 'category_ids'].includes(key),
  ),
)
const link = computed(() => {
  const { id, tab } = props.action.result
  if (!id || !tab || !props.action.project_id) return ''
  const query = tab === 'ai-tasks' ? 'job' : tab === 'datasets' ? 'version' : 'task'
  return `/projects/${props.action.project_id}/${tab}?${query}=${encodeURIComponent(id)}`
})
const canCancel = computed(
  () =>
    !!props.action.project_id &&
    props.action.state === 'submitted' &&
    props.action.tool !== 'create_dataset' &&
    ['queued', 'preparing', 'running', 'uploading', 'training'].includes(
      props.action.progress?.state || '',
    ),
)
function value(v: unknown) {
  return v === null
    ? '无'
    : typeof v === 'boolean'
      ? v
        ? '开启'
        : '关闭'
      : Array.isArray(v)
        ? v.length
          ? v.join('、')
          : '全部批次'
        : String(v)
}
</script>
<template>
  <section class="assistant-action" aria-label="待执行操作">
    <div class="action-title">
      <strong>{{ action.preview.title }}</strong
      ><NTag size="small" :bordered="false">{{ states[action.state] || action.state }}</NTag>
    </div>
    <p>
      项目：{{ action.preview.project
      }}<span v-if="action.preview.dataset"> · 数据集：{{ action.preview.dataset }}</span
      ><span v-if="action.preview.model"> · 模型：{{ action.preview.model }}</span>
    </p>
    <dl>
      <template v-for="[key, v] in parameters" :key="key"
        ><dt>{{ labels[key] || key }}</dt>
        <dd>{{ value(v) }}</dd></template
      >
    </dl>
    <template v-if="action.preview.images"
      ><strong>本次 {{ action.preview.images.length }} 张图片</strong>
      <details>
        <summary>查看图片范围</summary>
        <p v-for="image in action.preview.images" :key="image.id">{{ image.filename }}</p>
      </details></template
    >
    <p v-if="action.preview.categories">
      类别：{{ action.preview.categories.map((c) => `${c.name} ${c.description}`).join('、') }}
    </p>
    <template v-if="action.preview.report">
      <p>
        纳入 {{ action.preview.report.total }} 张 · 排除未完成
        {{ action.preview.report.excluded }} 张
      </p>
      <NAlert
        v-for="warning in action.preview.report.warnings"
        :key="warning"
        type="warning"
        :show-icon="false"
        >{{ warning }}</NAlert
      >
      <details>
        <summary>查看划分与类别覆盖</summary>
        <p>
          训练 {{ action.preview.report.splits.train }} · 验证
          {{ action.preview.report.splits.val }} · 测试 {{ action.preview.report.splits.test }}
        </p>
        <p v-for="category in action.preview.report.categories" :key="category.name">
          {{ category.name }}：训练 {{ category.train }} / 验证 {{ category.val }} / 测试
          {{ category.test }}
        </p>
      </details>
    </template>
    <p v-if="action.preview.notice">{{ action.preview.notice }}</p>
    <NAlert v-if="action.error || action.progress?.error" type="error" :show-icon="false">{{
      action.error || action.progress?.error
    }}</NAlert>
    <p v-if="action.progress?.state">
      任务状态：{{ states[action.progress.state] || action.progress.state
      }}<span v-if="action.progress.epoch !== undefined"> · 第 {{ action.progress.epoch }} 轮</span
      ><span v-if="action.progress.total !== undefined">
        · {{ action.progress.completed || 0 }}/{{ action.progress.total }}</span
      >
    </p>
    <div class="action-buttons">
      <p v-if="!action.project_id">目标项目已删除，此操作不能继续执行。</p>
      <template v-else-if="['pending', 'failed', 'interrupted'].includes(action.state)">
        <NButton type="primary" :disabled="busy" @click="$emit('decide', action.id, 'confirm')">{{
          action.state === 'pending' ? '确认执行' : '重试同一操作'
        }}</NButton>
        <NButton :disabled="busy" @click="$emit('decide', action.id, 'reject')">拒绝</NButton>
      </template>
      <RouterLink v-if="link" :to="link">查看任务结果</RouterLink>
      <NButton v-if="canCancel" :disabled="busy" @click="$emit('cancel', action.id)"
        >取消任务</NButton
      >
    </div>
  </section>
</template>
<style scoped>
.assistant-action {
  padding: 16px;
  border: 1px solid var(--border);
  background: var(--surface);
  border-radius: 12px;
  display: grid;
  gap: 12px;
}
.action-title,
.action-buttons {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.action-buttons {
  justify-content: flex-end;
  border-top: 1px solid var(--border);
  padding-top: 12px;
}
.assistant-action p {
  margin: 0;
  font-size: 12px;
  overflow-wrap: anywhere;
}
dl {
  display: grid;
  grid-template-columns: 96px minmax(0, 1fr) 96px minmax(0, 1fr);
  gap: 10px 12px;
  font-size: 12px;
  margin: 0;
}
dt {
  color: var(--muted);
}
dd {
  margin: 0;
  overflow-wrap: anywhere;
}
details {
  font-size: 12px;
}
summary {
  cursor: pointer;
  color: var(--accent);
}
</style>
