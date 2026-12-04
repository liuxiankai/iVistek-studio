<script setup lang="ts">
import { onUnmounted, ref, watch } from 'vue'
import { NAlert, NButton } from 'naive-ui'
import { Images, LockKeyhole, GitBranch } from '@lucide/vue'
import PagePagination from '../../components/PagePagination.vue'
import ReferenceList, { type DataReference } from '../projects/ReferenceList.vue'
import { request, message } from '../../lib/http'
import type { DatasetVersion } from './api'

const props = defineProps<{ version: DatasetVersion }>()
const expanded = ref(false),
  busy = ref(false),
  error = ref('')
interface References {
  items: DataReference[]
  total: number
  page: number
  page_size: number
}
const references = ref<References>()
let controller: AbortController | undefined
async function load(page = 1) {
  controller?.abort()
  const active = new AbortController()
  controller = active
  busy.value = true
  error.value = ''
  references.value = undefined
  try {
    const result = await request<References>(
      `/projects/${props.version.project_id}/datasets/${props.version.id}/references?page=${page}`,
      { signal: active.signal },
    )
    if (!Array.isArray(result.items) || !Number.isInteger(result.total))
      throw new Error('关联信息不完整，请重试')
    if (!active.signal.aborted) references.value = result
  } catch (cause) {
    if (!active.signal.aborted) error.value = message(cause)
  } finally {
    if (!active.signal.aborted) busy.value = false
  }
}
function toggle() {
  expanded.value = !expanded.value
  if (expanded.value) void load()
}
watch(
  () => props.version.id,
  () => {
    controller?.abort()
    expanded.value = false
    references.value = undefined
    error.value = ''
    busy.value = false
  },
)
onUnmounted(() => controller?.abort())
</script>
<template>
  <section class="dataset-lineage" aria-label="版本数据来源">
    <div class="lineage-facts">
      <div>
        <Images :size="18" />
        <div>
          <strong>原图共用</strong>
          <p>此版本引用项目原图，不另存一套图片。移入回收站后，历史版本仍保留对原图的引用。</p>
        </div>
      </div>
      <div>
        <LockKeyhole :size="18" />
        <div>
          <strong>标注已冻结</strong>
          <p>
            标注、类别及训练／验证／测试划分按创建时固定。修改当前标注后，需要创建新版本才能用于新训练。
          </p>
        </div>
      </div>
      <div>
        <GitBranch :size="18" />
        <div>
          <strong>{{ version.base_version_id ? '迭代版本' : '初始版本' }}</strong>
          <p v-if="version.base_version_id">基于已有版本继续迭代。</p>
          <p v-else>从创建时的项目图片与标注生成。</p>
          <RouterLink
            v-if="version.base_version_id"
            :to="`/projects/${version.project_id}/datasets?version=${version.base_version_id}`"
            >查看基础版本</RouterLink
          >
        </div>
      </div>
    </div>
    <NButton text type="primary" :aria-expanded="expanded" @click="toggle">{{
      expanded ? '收起关联记录' : '查看使用此版本的任务与后续版本'
    }}</NButton>
    <div v-if="expanded" class="related-records" role="region" aria-label="版本关联记录">
      <p v-if="busy" class="muted">正在读取关联记录…</p>
      <NAlert v-if="error" type="error" :show-icon="false"
        >{{ error }}<NButton text @click="load()">重试关联查询</NButton></NAlert
      >
      <template v-if="references">
        <p>
          共 {{ references.total }} 项关联记录与占用。可直接查看训练、模型来源、验证记录或后续版本。
        </p>
        <p v-if="!references.total" class="muted">此版本暂无关联记录。</p>
        <ReferenceList :items="references.items" />
        <PagePagination
          v-if="references.total > references.page_size"
          :page="references.page"
          :total="references.total"
          :page-size="references.page_size"
          :busy="busy"
          @change="load"
        />
      </template>
    </div>
  </section>
</template>
<style scoped>
.dataset-lineage {
  margin: 18px 0;
  padding: 18px 20px;
  background: var(--surface-soft);
  border: 1px solid var(--border);
  border-radius: 10px;
}
.lineage-facts {
  display: grid;
  grid-template-columns: 1fr 1.25fr 0.75fr;
  gap: 24px;
  margin-bottom: 14px;
}
.lineage-facts > div {
  display: flex;
  align-items: flex-start;
  gap: 10px;
}
.lineage-facts svg {
  color: var(--accent);
  flex-shrink: 0;
  margin-top: 2px;
}
.lineage-facts strong {
  font-size: 13px;
}
.lineage-facts p,
.related-records p {
  color: var(--text-secondary);
  font-size: 12px;
  line-height: 1.8;
  margin: 6px 0;
}
.lineage-facts a {
  font-size: 12px;
}
.related-records {
  border-top: 1px solid var(--border);
  padding-top: 12px;
  margin-top: 12px;
}
</style>
