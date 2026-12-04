<script setup lang="ts">
import { runsModels, managesProject } from '../accounts/session'
import { computed, ref, watch } from 'vue'
import { NButton } from 'naive-ui'
import {
  ArrowUpRight,
  Box,
  ChevronRight,
  Database,
  Download,
  FileOutput,
  FlaskConical,
} from '@lucide/vue'
import { request, message } from '../../lib/http'
import { dateLabel, projectPath, type Project } from '../projects/api'
import type { DatasetVersion } from '../datasets/api'
import { metricLabels, type ModelVersion } from './api'
import ModelExportDialog from './ModelExportDialog.vue'

const props = defineProps<{
  models: ModelVersion[]
  project: Project
  firstPage: boolean
  taskCount: number
}>()
const picked = ref('')
const model = computed(
  () => props.models.find((item) => item.id === picked.value) ?? props.models[0],
)
const exporting = ref<ModelVersion | null>(null)
const dataset = ref<DatasetVersion>()
const sourceError = ref('')
const reload = ref(0)
const base = projectPath(props.project.id)
watch(
  [() => model.value?.dataset_id, reload],
  async ([id], _, onCleanup) => {
    dataset.value = undefined
    sourceError.value = ''
    if (!id) return
    const controller = new AbortController()
    onCleanup(() => controller.abort())
    try {
      const result = await request<DatasetVersion>(base + '/datasets/' + encodeURIComponent(id), {
        signal: controller.signal,
      })
      if (!controller.signal.aborted) dataset.value = result
    } catch (error) {
      if (!controller.signal.aborted) sourceError.value = message(error)
    }
  },
  { immediate: true },
)
const metrics = computed(() =>
  Object.entries(metricLabels).filter(([key]) => Number.isFinite(model.value?.metrics[key])),
)
</script>
<template>
  <div v-if="model" class="versions-layout">
    <section class="versions-list" aria-label="选择模型版本">
      <h2>模型版本</h2>
      <button
        v-for="(item, index) in models"
        :key="item.id"
        type="button"
        :aria-pressed="model.id === item.id"
        @click="picked = item.id"
      >
        <Box :size="17" /><span
          ><strong>{{ item.name }}</strong
          ><small
            >{{ dateLabel(item.created_at)
            }}<template v-if="firstPage && index === 0"> · 最新生成</template></small
          ></span
        ><ChevronRight :size="15" />
      </button>
    </section>
    <article :key="model.id" class="version-detail page-enter" aria-label="模型版本详情">
      <header>
        <div>
          <h2>{{ model.name }}</h2>
          <p>
            生成于 {{ dateLabel(model.created_at) }}
            <template v-if="model.image_size"> · 输入尺寸 {{ model.image_size }} px</template>
          </p>
        </div>
        <div class="file-actions">
          <RouterLink
            v-slot="{ href, navigate }"
            custom
            :to="{ path: base + '/validation', query: { compareModel: model.id } }"
            ><NButton tag="a" :href="href" @click="navigate">对比验证结果</NButton></RouterLink
          >
          <RouterLink
            v-if="!(project.archived || !runsModels(project))"
            v-slot="{ href, navigate }"
            custom
            :to="{ path: base + '/validation', query: { model: model.id } }"
            ><NButton tag="a" type="primary" :href="href" @click="navigate"
              ><FlaskConical :size="15" />验证模型</NButton
            ></RouterLink
          >
        </div>
      </header>
      <section class="version-results">
        <h3>训练结果</h3>
        <dl v-if="metrics.length">
          <div v-for="[key, label] in metrics" :key="key">
            <dt>{{ label }}</dt>
            <dd>{{ (model.metrics[key]! * 100).toFixed(1) }}<small>%</small></dd>
          </div>
        </dl>
        <p v-else>此版本没有记录训练指标。</p>
      </section>
      <section class="version-source">
        <h3>来源数据集</h3>
        <RouterLink
          v-if="model.dataset_id"
          :to="{ path: base + '/datasets', query: { version: model.dataset_id } }"
          ><Database :size="16" />{{ dataset?.name || '查看数据集版本' }}<ArrowUpRight :size="14"
        /></RouterLink>
        <p v-else>未记录来源数据集。</p>
        <p v-if="dataset?.report?.splits">
          训练 {{ dataset.report.splits.train }} 张 · 验证 {{ dataset.report.splits.val }} 张 · 测试
          {{ dataset.report.splits.test }} 张
        </p>
        <p v-if="sourceError" role="status">
          {{ sourceError }} <NButton text @click="reload++">重试</NButton>
        </p>
        <RouterLink
          :to="{ path: base + '/training', query: { task: model.id } }"
          class="version-run"
          >查看来源训练 <ArrowUpRight :size="14"
        /></RouterLink>
      </section>
      <footer>
        <div>
          <h3>模型文件</h3>
          <p>best.pt · {{ (model.size_bytes / 1024 ** 2).toFixed(1) }} MiB</p>
        </div>
        <div v-if="managesProject(project)" class="file-actions">
          <NButton tag="a" :href="'/api' + base + '/models/' + model.id + '/download'" size="small"
            ><Download :size="14" />下载 best.pt</NButton
          ><NButton size="small" @click="exporting = model"
            ><FileOutput :size="14" />导出 ONNX</NButton
          >
        </div>
      </footer>
    </article>
  </div>
  <div v-else class="empty-state">
    <Box :size="30" />
    <h3>暂无模型版本</h3>
    <p>训练成功并保存权重后，模型版本会出现在这里。</p>
    <RouterLink :to="taskCount ? { query: { view: 'tasks' } } : base + '/datasets'">{{
      taskCount ? '查看训练任务' : '查看数据集版本'
    }}</RouterLink>
  </div>
  <ModelExportDialog
    v-if="exporting"
    :model="exporting"
    :project="project"
    @close="exporting = null"
  />
</template>
<style scoped>
.versions-layout {
  display: grid;
  grid-template-columns: clamp(235px, 24%, 365px) minmax(0, 1fr);
  gap: 30px;
  align-items: start;
}
.versions-list {
  border-right: 1px solid var(--border);
  padding-right: 18px;
}
.versions-list h2 {
  margin: 0 0 12px 8px;
  font-size: 14px;
}
.versions-list button {
  display: flex;
  width: 100%;
  align-items: center;
  gap: 10px;
  text-align: left;
  background: transparent;
  color: var(--text-secondary);
  border: 1px solid transparent;
  border-radius: 6px;
  padding: 12px 9px;
  cursor: pointer;
  font: inherit;
}
.versions-list button:hover {
  background: var(--surface-hover);
}
.versions-list button[aria-pressed='true'] {
  background: var(--accent-soft);
  color: var(--accent);
  border-color: var(--accent-border);
}
.versions-list button span {
  flex: 1;
  min-width: 0;
}
.versions-list strong,
.versions-list small {
  display: block;
  overflow-wrap: anywhere;
}
.versions-list strong {
  font-size: 13px;
}
.versions-list small,
.version-detail p,
.version-detail dt {
  color: var(--muted);
  font-size: 12px;
}
.version-detail {
  min-width: 0;
}
.version-detail header,
.version-detail footer,
.file-actions {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.version-detail header h2 {
  font-size: 20px;
  line-height: 1.4;
}
.version-detail p {
  margin: 4px 0 0;
}
.version-detail section,
.version-detail footer {
  border-top: 1px solid var(--border);
  margin-top: 22px;
  padding-top: 18px;
}
.version-detail h3 {
  margin: 0 0 8px;
}
.version-results dl {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(90px, 1fr));
  gap: 14px;
  margin: 12px 0 0;
  padding: 16px;
  background: var(--surface-soft);
  border-radius: 8px;
}
.version-results dd {
  font-size: 23px;
  font-weight: 650;
  font-variant-numeric: tabular-nums;
  margin: 3px 0 0;
}
.version-results dd small {
  font-size: 13px;
  margin-left: 2px;
}
.version-source a {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: var(--accent);
}
.version-source .version-run {
  display: flex;
  width: fit-content;
  margin-top: 12px;
  font-size: 12px;
}
.file-actions {
  justify-content: flex-end;
  flex-wrap: wrap;
}
</style>
