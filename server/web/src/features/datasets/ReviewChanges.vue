<script setup lang="ts">
import { computed, onUnmounted, ref } from 'vue'
import { NAlert, NButton, NTag } from 'naive-ui'
import PagePagination from '../../components/PagePagination.vue'
import { request, message } from '../../lib/http'
import { imageUrl, projectPath } from '../projects/api'
import AnnotationCanvas from '../annotations/AnnotationCanvas.vue'
import { reviewLabels } from '../validation/api'
import {
  splitLabels,
  type ComparedImage,
  type DatasetOptions,
  type DatasetPreview,
  type DatasetVersion,
  type ReviewChange,
} from './api'

const props = defineProps<{
  projectId: string
  runId: string
  preview: DatasetPreview
  base: DatasetVersion
  options: DatasetOptions
  rows: ReviewChange[]
}>()
const labels = {
  changed: '标注变化',
  unchanged: '标注相同',
  added: '新增图片',
  trashed: '已移入回收站',
  unfinished: '已清空标注',
}
const groups = computed(() => ({
  review: props.rows
    .filter((row) => row.status !== null)
    .sort(
      (a, b) =>
        Number(a.change === 'unchanged') - Number(b.change === 'unchanged') ||
        a.filename.localeCompare(b.filename),
    ),
  other: props.rows
    .filter((row) => row.status === null)
    .sort((a, b) => a.filename.localeCompare(b.filename)),
}))
const group = ref<'review' | 'other'>(
    groups.value.review.length || !groups.value.other.length ? 'review' : 'other',
  ),
  page = ref(1),
  size = ref(12),
  selected = ref<ReviewChange | null>(null),
  detail = ref<{ before: ComparedImage | null; after: ComparedImage | null } | null>(null),
  error = ref('')
const visible = computed(() =>
  groups.value[group.value].slice((page.value - 1) * size.value, page.value * size.value),
)
const changed = computed(() => groups.value.review.filter((row) => row.change === 'changed').length)
let controller: AbortController | undefined
function close() {
  controller?.abort()
  selected.value = null
  detail.value = null
  error.value = ''
}
function choose(value: 'review' | 'other') {
  close()
  group.value = value
  page.value = 1
}
async function open(row: ReviewChange) {
  close()
  selected.value = row
  const active = new AbortController()
  controller = active
  const query = new URLSearchParams({
    review_run: props.runId,
    image_id: row.id,
    fingerprint: props.preview.fingerprint,
  })
  try {
    const data = await request<{
      detail: { before: ComparedImage | null; after: ComparedImage | null }
    }>(`${projectPath(props.projectId)}/datasets/preview?${query}`, {
      method: 'POST',
      body: JSON.stringify(props.options),
      signal: active.signal,
      timeoutMs: 120000,
    })
    if (!active.signal.aborted) detail.value = data.detail
  } catch (cause) {
    if (!active.signal.aborted) error.value = message(cause)
  }
}
onUnmounted(close)
const sides = computed(() =>
  (['before', 'after'] as const).map((key) => {
    const image = detail.value?.[key]
    return {
      key,
      image,
      title: key === 'before' ? '基础快照' : '拟创建版本',
      categories: key === 'before' ? props.base.report.categories : props.preview.report.categories,
      boxes:
        image?.objects.map((b) => ({
          ...b,
          id: b.id.replaceAll('-', ''),
          category_id: b.category_id.replaceAll('-', ''),
        })) ?? [],
    }
  }),
)
const edits = computed(() => {
  if (!detail.value?.before || !detail.value.after || selected.value?.change !== 'changed')
    return ''
  const old = new Map(detail.value.before.objects.map((box) => [box.id, box]))
  let added = 0,
    moved = 0,
    resized = 0,
    reclassified = 0
  for (const box of detail.value.after.objects) {
    const prior = old.get(box.id)
    if (!prior) {
      added++
      continue
    }
    old.delete(box.id)
    if (prior.x !== box.x || prior.y !== box.y) moved++
    if (prior.width !== box.width || prior.height !== box.height) resized++
    if (prior.category_id !== box.category_id) reclassified++
  }
  return [
    [added, '新增'],
    [old.size, '删除'],
    [moved, '位置调整'],
    [resized, '尺寸调整'],
    [reclassified, '类别调整'],
  ]
    .filter(([count]) => count)
    .map(([count, label]) => `${label} ${count} 个框`)
    .join(' · ')
})
</script>
<template>
  <section class="review-changes" aria-label="版本图片变化">
    <header>
      <h3>图片变化</h3>
      <span>本次复核 {{ groups.review.length }} 张，其中 {{ changed }} 张标注变化</span>
    </header>
    <template v-if="selected">
      <div class="detail-heading">
        <NButton size="small" @click="close">返回列表</NButton
        ><strong>{{ selected.filename }}</strong
        ><span>{{ labels[selected.change] }}</span>
      </div>
      <NAlert v-if="error" type="error" :show-icon="false" role="alert">{{ error }}</NAlert>
      <template v-else-if="detail"
        ><p v-if="edits">{{ edits }}</p>
        <div class="pair">
          <figure v-for="side in sides" :key="side.key">
            <figcaption>
              <strong>{{ side.title }}</strong
              ><span v-if="side.image">{{
                side.boxes.length ? side.boxes.length + ' 个目标' : '已确认无目标'
              }}</span>
            </figcaption>
            <div v-if="side.image" class="canvas-frame">
              <AnnotationCanvas
                :src="
                  selected.change === 'trashed'
                    ? '/api' + projectPath(projectId) + '/recycle-bin/' + selected.id + '/thumbnail'
                    : imageUrl(projectId, selected.id, 'original')
                "
                :width="side.image.width"
                :height="side.image.height"
                :boxes="side.boxes"
                :categories="side.categories"
                category=""
                selected=""
                readonly
                :allow-draw="false"
              />
            </div>
            <p v-else>{{ side.key === 'before' ? '基础版本未包含此图' : '当前方案未纳入此图' }}</p>
          </figure>
        </div></template
      >
      <p v-else role="status">正在读取图片对照…</p>
    </template>
    <template v-else>
      <nav aria-label="变化来源">
        <button type="button" :aria-pressed="group === 'review'" @click="choose('review')">
          本次复核图片 <b>{{ groups.review.length }}</b>
        </button>
        <button type="button" :aria-pressed="group === 'other'" @click="choose('other')">
          其他工作区改动 <b>{{ groups.other.length }}</b>
        </button>
      </nav>
      <div v-if="visible.length" class="rows">
        <button
          v-for="row in visible"
          :key="row.id"
          type="button"
          :aria-label="'对照 ' + row.filename"
          @click="open(row)"
        >
          <strong>{{ row.filename }}</strong
          ><span>{{ row.status ? reviewLabels[row.status] : '工作区' }}</span>
          <span>{{
            row.after_split
              ? splitLabels[row.after_split]
              : row.before_split
                ? splitLabels[row.before_split] + ' → 未纳入'
                : '未纳入'
          }}</span>
          <NTag
            size="small"
            :bordered="false"
            :type="row.change === 'unchanged' ? 'default' : 'info'"
            >{{ labels[row.change] }}</NTag
          ><span aria-hidden="true">›</span>
        </button>
      </div>
      <p v-else>{{ group === 'review' ? '此次验证尚无复核图片。' : '其余工作区图片没有变化。' }}</p>
      <PagePagination
        v-if="groups[group].length > 12"
        :page="page"
        :page-size="size"
        :total="groups[group].length"
        @change="page = $event"
        @size-change="
          (value) => {
            size = value
            page = 1
          }
        "
      />
    </template>
  </section>
</template>
<style scoped>
.review-changes {
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 16px;
  margin-bottom: 16px;
  background: var(--surface);
}
header,
.detail-heading,
nav,
figcaption {
  display: flex;
  align-items: center;
  gap: 12px;
}
h3,
p,
figure {
  margin: 0;
}
header span,
.detail-heading span,
figcaption span,
.rows span,
p {
  color: var(--muted);
  font-size: 13px;
}
nav,
.detail-heading {
  margin: 12px 0;
}
nav {
  border-bottom: 1px solid var(--border);
  gap: 16px;
}
nav button,
.rows button {
  font: inherit;
  color: inherit;
  background: none;
  border: 0;
  cursor: pointer;
}
nav button {
  padding: 6px 0;
  border-bottom: 2px solid transparent;
}
nav button[aria-pressed='true'] {
  border-color: var(--accent);
  color: var(--accent);
  font-weight: 600;
}
nav b {
  font-size: 12px;
  color: var(--muted);
}
.rows {
  max-height: 270px;
  overflow: auto;
}
.rows button {
  display: grid;
  grid-template-columns: minmax(100px, 1fr) 80px 116px 98px 12px;
  align-items: center;
  gap: 8px;
  padding: 8px;
  width: 100%;
  text-align: left;
  border-bottom: 1px solid var(--border);
}
.rows button:hover {
  background: var(--surface-variant);
}
.rows button strong {
  overflow-wrap: anywhere;
}
.rows .n-tag {
  justify-self: start;
}
.pair {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px;
  margin-top: 10px;
}
figcaption {
  justify-content: space-between;
  margin-bottom: 6px;
}
figure {
  min-width: 0;
}
.canvas-frame {
  height: 240px;
  overflow: hidden;
  border-radius: 6px;
}
.canvas-frame :deep(.annotation-canvas-shell) {
  height: 100%;
  min-height: 0;
}
.canvas-frame :deep(.canvas-tool-group button:not(:last-child)),
.canvas-frame :deep(.canvas-tool-label) {
  display: none;
}
figure p {
  background: var(--surface-variant);
  padding: 18px;
}
</style>
