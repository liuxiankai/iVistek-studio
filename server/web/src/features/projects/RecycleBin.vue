<script setup lang="ts">
import { managesProject } from '../accounts/session'
import { computed, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { NAlert, NButton, NCheckbox, NTable, NInput } from 'naive-ui'
import AppDialog from '../../components/AppDialog.vue'
import PagePagination from '../../components/PagePagination.vue'
import { message, request } from '../../lib/http'
import { projectPath, type Page, type Project } from './api'
import ImageReferences from './ImageReferences.vue'
import { Search, RefreshCw, RotateCcw, Trash2, ImageOff, X } from '@lucide/vue'

const props = defineProps<{ project: Project }>()
const emit = defineEmits<{ changed: [] }>()
const route = useRoute()
type Retention = 'all' | 'reclaimable' | 'retained' | 'blocked'
const status = ref<Retention>(route.query.reclaimable === 'true' ? 'reclaimable' : 'all')
const filters: { key: Retention; label: string }[] = [
  { key: 'all', label: '全部图片' },
  { key: 'reclaimable', label: '可清理' },
  { key: 'retained', label: '历史引用保留' },
  { key: 'blocked', label: '暂不可清理' },
]
const statusLabels: Record<string, string> = {
  reclaimable: '可清理',
  retained: '历史引用保留',
  blocked: '暂不可清理',
}
const inspecting = ref<Entry>()
interface Entry {
  id: string
  filename: string
  size_bytes: number
  can_purge?: boolean
  deleted_at: string
  retention?: Exclude<Retention, 'all'>
  reason?: string
  references: { kind: string; id: string; name: string; href?: string }[]
}
const items = ref<Entry[]>([]),
  selected = ref<string[]>([]),
  total = ref(0),
  page = ref(1)
const busy = ref(false),
  error = ref(''),
  outcome = ref(''),
  confirming = ref(false)
const search = ref(typeof route.query.search === 'string' ? route.query.search : '')
const pageSize = ref(48)
interface Summary {
  images: number
  bytes: number
  reclaimable: number
  retained?: number
  blocked?: number
}
const summary = ref<Summary>()
interface PurgePreview {
  selected_count: number
  eligible_ids: string[]
  retained_count: number
  blocked_count: number
  estimated_bytes: number
  estimate_complete: boolean
  skipped: { id: string; filename: string; reason: string }[]
}
const preview = ref<PurgePreview>()
const importing = ref(false)
const failedImages = ref<string[]>([])
const purgeIds = ref<string[]>([])
const selectedBytes = computed(() =>
  items.value
    .filter((i) => selected.value.includes(i.id))
    .reduce((sum, i) => sum + i.size_bytes, 0),
)
const allSelected = computed(
  () => items.value.length > 0 && items.value.every((i) => selected.value.includes(i.id)),
)
function bytes(value: number) {
  if (value < 1024) return `${value} B`
  if (value < 1024 ** 2) return `${(value / 1024).toFixed(1)} KiB`
  return value < 1024 ** 3
    ? `${(value / 1024 ** 2).toFixed(1)} MiB`
    : `${(value / 1024 ** 3).toFixed(2)} GiB`
}
async function choosePurge(ids: string[]) {
  if (busy.value || props.project.archived || !managesProject(props.project) || !ids.length) return
  purgeIds.value = [...ids]
  confirming.value = true
  await checkPurge()
}
async function checkPurge() {
  if (busy.value) return
  busy.value = true
  error.value = ''
  preview.value = undefined
  try {
    const result = await request<PurgePreview>(`${base}/purge-preview`, {
      method: 'POST',
      body: JSON.stringify({ image_ids: purgeIds.value }),
    })
    if (
      !Array.isArray(result.eligible_ids) ||
      result.eligible_ids.some((id) => !purgeIds.value.includes(id)) ||
      !Array.isArray(result.skipped) ||
      !Number.isFinite(result.estimated_bytes) ||
      result.selected_count !== purgeIds.value.length
    )
      throw new Error('清理预览不完整，请重新检查')
    preview.value = result
  } catch (cause) {
    error.value = message(cause)
  } finally {
    busy.value = false
  }
}
function toggleAll() {
  selected.value = allSelected.value ? [] : items.value.map((i) => i.id)
}
async function filter(value: Retention) {
  if (busy.value || confirming.value) return
  status.value = value
  await load(1)
}
function submitSearch() {
  if (!busy.value && !confirming.value) void load(1)
}
function clearSearch() {
  search.value = ''
  submitSearch()
}
function resetFilters() {
  search.value = ''
  void filter('all')
}
function resize(size: number) {
  if (busy.value || confirming.value) return
  pageSize.value = size
  void load(1)
}
function restorePreview() {
  if (!inspecting.value) return
  void act('restore', [inspecting.value.id])
  inspecting.value = undefined
}
const base = `${projectPath(props.project.id)}/recycle-bin`
async function load(target = page.value) {
  busy.value = true
  error.value = ''
  try {
    const data = await request<
      Page<Entry> & {
        summary?: Summary
        importing?: boolean
      }
    >(
      `${base}?page=${target}&page_size=${pageSize.value}&status=${status.value}&reclaimable=${status.value === 'reclaimable'}&search=${encodeURIComponent(search.value.trim())}`,
    )
    summary.value = data.summary
    importing.value = !!data.importing
    items.value = data.items
    total.value = data.total
    page.value = target
    selected.value = []
  } catch (cause) {
    error.value = message(cause)
    items.value = []
    selected.value = []
    summary.value = undefined
    total.value = 0
  } finally {
    busy.value = false
  }
}
async function act(action: 'restore' | 'purge', ids = selected.value) {
  if (busy.value || props.project.archived || !managesProject(props.project) || !ids.length) return
  busy.value = true
  error.value = ''
  outcome.value = ''
  try {
    const data = await request<{
      restored_ids?: string[]
      results?: { state: string; released_bytes: number; error: string }[]
      skipped: { id: string; reason: string }[]
    }>(`${base}/${action}`, { method: 'POST', body: JSON.stringify({ image_ids: ids }) })
    outcome.value =
      action === 'restore'
        ? `已恢复 ${data.restored_ids?.length ?? 0} 张图片。`
        : `已完成 ${data.results?.filter((r) => r.state === 'completed').length ?? 0} 项文件清理；累计确认释放 ${bytes(data.results?.reduce((sum, r) => sum + r.released_bytes, 0) ?? 0)}。`
    const reasons = [
      ...data.skipped.map((r) => r.reason),
      ...(data.results ?? []).filter((r) => r.error).map((r) => r.error),
    ]
    if (reasons.length) outcome.value += ` 未完成：${reasons.join('；')}`
    confirming.value = false
    await load(page.value)
    if (!items.value.length && page.value > 1) await load(page.value - 1)
    emit('changed')
  } catch (cause) {
    error.value = message(cause)
  } finally {
    busy.value = false
  }
}
onMounted(() => load(1))
</script>
<template>
  <section class="recycle-workspace">
    <header class="panel-heading">
      <div>
        <h2>
          图片回收站 <span class="count">{{ summary?.images ?? total }}</span>
        </h2>
        <p>原图占用 {{ summary ? bytes(summary.bytes) : '—' }} · 永久删除后释放空间</p>
      </div>
      <NButton :disabled="busy || confirming" :loading="busy" @click="load()"
        ><RefreshCw :size="16" />刷新</NButton
      >
    </header>
    <NAlert v-if="error" type="error" :show-icon="false">{{ error }}</NAlert>
    <NAlert v-if="outcome" type="info" :show-icon="false">{{ outcome }}</NAlert>
    <NAlert v-if="importing" type="info" :show-icon="false"
      >项目正在导入图片，完成后可进行永久删除。</NAlert
    >
    <p v-if="status === 'retained'" class="retention-help">
      这些图片仍被数据集版本、验证记录或 AI
      候选记录使用。可恢复图片，或进入对应数据集查看「引用与删除影响」。删除版本后仍需回来单独确认清理原图。
    </p>
    <p v-if="status === 'blocked'" class="retention-help">
      任务占用或项目状态暂时阻止清理。完成任务或恢复项目后，点击刷新重新检查。
    </p>
    <div class="recycle-toolbar">
      <div class="recycle-filters" aria-label="回收站状态">
        <button
          v-for="item in filters"
          :key="item.key"
          :aria-label="item.label"
          :class="{ active: status === item.key }"
          :aria-pressed="status === item.key"
          :disabled="busy || confirming"
          @click="filter(item.key)"
        >
          {{ item.label
          }}<span v-if="summary">{{
            item.key === 'all' ? summary.images : (summary[item.key] ?? '—')
          }}</span>
        </button>
      </div>
      <form class="recycle-search" @submit.prevent="submitSearch">
        <NInput
          v-model:value="search"
          placeholder="搜索图片名称"
          :input-props="{ 'aria-label': '搜索回收站图片' }"
          clearable
          :disabled="busy || confirming"
          @clear="clearSearch"
          ><template #prefix><Search :size="16" /></template></NInput
        ><NButton :disabled="busy || confirming" attr-type="submit">搜索</NButton>
      </form>
    </div>
    <div v-if="!items.length && !error" class="recycle-empty">
      <Trash2 :size="34" />
      <h3>
        {{
          busy
            ? '正在加载图片…'
            : search || status !== 'all'
              ? '没有符合条件的图片'
              : '回收站是空的'
        }}
      </h3>
      <p>
        {{
          search || status !== 'all'
            ? '试试其他名称，或查看全部图片。'
            : '从图片数据中移除的图片会出现在这里。'
        }}
      </p>
      <NButton v-if="search || status !== 'all'" :disabled="busy" @click="resetFilters"
        >查看全部图片</NButton
      >
    </div>
    <div v-if="items.length" class="recycle-table">
      <NTable :bordered="false" :single-line="true"
        ><thead>
          <tr>
            <th class="selection-cell">
              <NCheckbox
                :checked="allSelected"
                :indeterminate="selected.length > 0 && !allSelected"
                :disabled="busy || project.archived || !managesProject(project) || confirming"
                aria-label="全选当前页"
                @update:checked="toggleAll"
              />
            </th>
            <th>图片</th>
            <th>状态与引用</th>
            <th>移除时间</th>
            <th class="row-actions">操作</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="item in items"
            :key="item.id"
            :class="{ selected: selected.includes(item.id) }"
          >
            <td class="selection-cell">
              <NCheckbox
                :aria-label="`选择回收站图片 ${item.filename}`"
                :disabled="busy || project.archived || !managesProject(project) || confirming"
                :checked="selected.includes(item.id)"
                @update:checked="
                  (checked) =>
                    (selected = checked
                      ? [...selected, item.id]
                      : selected.filter((id) => id !== item.id))
                "
              />
            </td>
            <td>
              <div class="recycle-image">
                <button
                  class="thumbnail-button"
                  :aria-label="`查看图片 ${item.filename}`"
                  @click="inspecting = item"
                >
                  <img
                    v-if="!failedImages.includes(item.id)"
                    :src="`/api${base}/${item.id}/thumbnail`"
                    alt=""
                    loading="lazy"
                    @error="failedImages.push(item.id)"
                  /><ImageOff v-else :size="24" />
                </button>
                <div class="image-name">
                  <strong :title="item.filename">{{ item.filename }}</strong
                  ><span>{{ bytes(item.size_bytes) }}</span>
                </div>
              </div>
            </td>
            <td>
              <span class="retention-status" :class="{ ready: item.can_purge }">{{
                statusLabels[item.retention ?? ''] ??
                (item.references.length ? '历史引用保留' : item.can_purge ? '可清理' : '暂不可清理')
              }}</span>
              <p v-if="item.reason" class="retention-reason">{{ item.reason }}</p>
              <div v-if="item.references[0]" class="reference-summary">
                <RouterLink
                  v-if="item.references[0].kind === 'dataset_version'"
                  :to="`/projects/${project.id}/datasets?version=${item.references[0].id}`"
                  >数据集：{{ item.references[0].name }}</RouterLink
                ><RouterLink v-else-if="item.references[0].href" :to="item.references[0].href"
                  >查看关联记录</RouterLink
                ><span v-else>{{ item.references[0].name }}</span
                ><small v-if="item.references.length > 1">
                  等 {{ item.references.length }} 项</small
                >
              </div>
              <div class="reference-detail">
                <NButton text size="small" @click="inspecting = item">查看完整引用</NButton>
              </div>
            </td>
            <td class="removed-date">
              {{ new Date(item.deleted_at).toLocaleDateString('zh-CN')
              }}<small>{{
                new Date(item.deleted_at).toLocaleTimeString('zh-CN', {
                  hour: '2-digit',
                  minute: '2-digit',
                })
              }}</small>
            </td>
            <td class="row-actions">
              <NButton
                v-if="!(project.archived || !managesProject(project))"
                secondary
                :disabled="busy || confirming"
                :aria-label="`恢复图片 ${item.filename}`"
                @click="act('restore', [item.id])"
                ><RotateCcw :size="15" />恢复</NButton
              ><NButton
                v-if="!(project.archived || !managesProject(project))"
                quaternary
                circle
                :disabled="busy || confirming || !item.can_purge"
                :aria-label="`永久删除图片 ${item.filename}`"
                @click="choosePurge([item.id])"
                ><Trash2 :size="17"
              /></NButton>
            </td>
          </tr></tbody
      ></NTable>
    </div>
    <div v-if="selected.length" class="recycle-selection" role="region" aria-label="已选图片操作">
      <div>
        <strong>已选 {{ selected.length }} 张</strong><span>{{ bytes(selectedBytes) }} 原图</span
        ><NButton text :disabled="busy || confirming" @click="selected = []"
          ><X :size="14" />取消选择</NButton
        >
      </div>
      <div>
        <NButton :disabled="busy || confirming" @click="act('restore')"
          ><RotateCcw :size="16" />恢复所选图片</NButton
        ><NButton
          type="error"
          secondary
          :disabled="busy || confirming"
          @click="choosePurge(selected)"
          ><Trash2 :size="16" />永久删除所选图片</NButton
        >
      </div>
    </div>
    <PagePagination
      v-if="total"
      :page="page"
      :total="total"
      :page-size="pageSize"
      :busy="busy || confirming"
      @change="load"
      @size-change="resize"
    />
    <AppDialog
      v-if="inspecting"
      :title="`图片引用：${inspecting.filename}`"
      @close="inspecting = undefined"
      ><div class="dialog-body">
        <div class="recycle-preview">
          <img :src="`/api${base}/${inspecting.id}/thumbnail`" :alt="inspecting.filename" />
        </div>
        <ImageReferences
          :project-id="project.id"
          :image-id="inspecting.id"
          @navigate="inspecting = undefined"
        />
      </div>
      <div v-if="!(project.archived || !managesProject(project))" class="dialog-footer">
        <NButton :disabled="busy" @click="restorePreview">恢复这张图片</NButton>
      </div></AppDialog
    >
    <AppDialog v-if="confirming" title="永久删除图片" :busy="busy" @close="confirming = false"
      ><div class="dialog-body">
        <p v-if="busy && !preview">正在检查所选图片的引用与文件大小…</p>
        <template v-if="preview">
          <div class="purge-summary">
            <div>
              <span>选中图片</span><strong>{{ preview.selected_count }} 张</strong>
            </div>
            <div>
              <span>本次可删除</span><strong>{{ preview.eligible_ids.length }} 张</strong>
            </div>
            <div>
              <span>保留或跳过</span
              ><strong>{{ preview.retained_count + preview.blocked_count }} 张</strong>
            </div>
            <div>
              <span>{{ preview.estimate_complete ? '预计释放' : '已核实的可释放空间' }}</span
              ><strong>{{ bytes(preview.estimated_bytes) }}</strong>
            </div>
          </div>
          <p v-if="preview.eligible_ids.length">
            仅永久删除以上可删除的
            <strong>{{ preview.eligible_ids.length }} 张</strong
            >图片及其当前标注，无法恢复。文件大小包含原图和缩略图，以执行结果为准。
          </p>
          <p v-else>所选图片当前均不能永久删除，可以取消后查看保留原因或恢复图片。</p>
          <p v-if="!preview.estimate_complete" class="muted">
            部分文件未能完整统计，空间估算不完整。
          </p>
          <details v-if="preview.skipped.length" class="purge-skipped" open>
            <summary>以下 {{ preview.skipped.length }} 张图片本次不删除</summary>
            <ul>
              <li v-for="item in preview.skipped" :key="item.id">
                <strong>{{ item.filename }}</strong
                ><span>{{ item.reason }}</span>
              </li>
            </ul>
          </details>
          <p class="muted">
            确认时会再次检查引用。预览中需保留的图片，即使稍后解除引用，也不会加入本次删除。
          </p>
        </template>
        <NAlert v-if="error" type="error">{{ error }}</NAlert>
      </div>
      <div class="dialog-footer">
        <NButton :disabled="busy" @click="confirming = false">取消</NButton
        ><NButton :disabled="busy" @click="checkPurge">重新检查</NButton
        ><NButton
          type="error"
          :loading="busy"
          :disabled="busy || !preview?.eligible_ids.length"
          @click="preview && act('purge', preview.eligible_ids)"
          >确认永久删除</NButton
        >
      </div></AppDialog
    >
  </section>
</template>
<style scoped>
.recycle-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  margin: 22px 0 16px;
  flex-wrap: wrap;
}
.recycle-filters span {
  margin-left: 6px;
  font-size: 11px;
  opacity: 0.8;
}
.retention-help {
  color: var(--text-secondary);
  font-size: 13px;
  line-height: 1.7;
}
.retention-reason {
  max-width: 270px;
  margin: 6px 0;
  color: var(--text-secondary);
  font-size: 12px;
}
.purge-summary {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
  margin-bottom: 20px;
}
.purge-summary > div {
  display: grid;
  gap: 8px;
  padding: 14px;
  background: var(--surface-soft);
  border-radius: 8px;
}
.purge-summary span {
  color: var(--text-secondary);
  font-size: 12px;
}
.purge-summary strong {
  font-size: 20px;
}
.purge-skipped {
  margin: 16px 0;
}
.purge-skipped ul {
  max-height: 220px;
  overflow-y: auto;
  padding: 0;
  list-style: none;
}
.purge-skipped li {
  padding: 8px 0;
  border-bottom: 1px solid var(--border);
  display: grid;
  gap: 4px;
  overflow-wrap: anywhere;
}
.purge-skipped li span {
  font-size: 12px;
  color: var(--text-secondary);
}
.recycle-filters {
  flex-wrap: wrap;
  display: flex;
  padding: 4px;
  gap: 4px;
  background: var(--surface-soft);
  border-radius: 9px;
}
.recycle-filters button {
  border: 0;
  background: none;
  color: var(--text-secondary);
  border-radius: 6px;
  padding: 7px 14px;
  cursor: pointer;
  font: inherit;
  font-size: 13px;
}
.recycle-filters button.active {
  color: var(--accent);
  background: var(--surface);
  box-shadow: 0 1px 4px #0000000c;
  font-weight: 600;
}
.recycle-search {
  display: flex;
  gap: 8px;
  width: 330px;
}
.recycle-table {
  overflow-x: auto;
  border: 1px solid var(--border);
  border-radius: 12px;
}
.recycle-table table {
  min-width: 760px;
}
.selection-cell {
  width: 42px;
}
.recycle-image {
  display: flex;
  align-items: center;
  gap: 14px;
}
.thumbnail-button {
  border: 1px solid var(--border);
  border-radius: 8px;
  width: 92px;
  height: 68px;
  padding: 0;
  overflow: hidden;
  display: grid;
  place-items: center;
  background: var(--surface-soft);
  color: var(--text-secondary);
  cursor: pointer;
  flex-shrink: 0;
}
.thumbnail-button img {
  width: 100%;
  height: 100%;
  object-fit: contain;
}
.image-name {
  display: grid;
  gap: 6px;
  min-width: 0;
}
.image-name strong {
  font-size: 13px;
  font-weight: 500;
  max-width: 230px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.image-name span,
.removed-date small {
  color: var(--text-secondary);
  font-size: 12px;
  display: block;
}
.retention-status {
  display: inline-block;
  padding: 3px 8px;
  border-radius: 5px;
  background: var(--surface-soft);
  color: var(--text-secondary);
  font-size: 12px;
}
.retention-status.ready {
  background: var(--accent-soft);
  color: var(--accent);
}
.reference-summary {
  font-size: 12px;
  margin: 6px 0 3px;
  max-width: 220px;
  overflow-wrap: anywhere;
}
.reference-detail {
  margin-top: 5px;
}
.row-actions {
  white-space: nowrap;
  text-align: right;
}
.row-actions .n-button + .n-button {
  margin-left: 8px;
}
.selected td {
  background: var(--accent-soft);
}
.recycle-selection {
  position: sticky;
  bottom: 80px;
  z-index: 5;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 14px 18px;
  margin: 16px 0;
  border: 1px solid var(--accent);
  border-radius: 12px;
  background: var(--surface);
  box-shadow: 0 6px 24px #00000010;
  flex-wrap: wrap;
}
.recycle-selection > div {
  display: flex;
  gap: 14px;
  align-items: center;
  flex-wrap: wrap;
}
.recycle-selection span {
  color: var(--text-secondary);
  font-size: 12px;
}
.recycle-empty {
  display: grid;
  justify-items: center;
  padding: 64px 20px;
  border: 1px dashed var(--border);
  border-radius: 12px;
  color: var(--text-secondary);
}
.recycle-empty h3 {
  margin: 18px 0 0;
  color: var(--text);
}
.recycle-preview {
  height: 180px;
  border-radius: 10px;
  background: var(--surface-soft);
  display: grid;
  place-items: center;
  margin-bottom: 20px;
}
.recycle-preview img {
  max-width: 100%;
  max-height: 180px;
  object-fit: contain;
}
@media (max-width: 800px) {
  .recycle-search {
    width: 100%;
  }
}
</style>
