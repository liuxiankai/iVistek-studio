<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { NAlert, NButton, NSelect, NTable, useMessage } from 'naive-ui'
import { Plus, Download, Trash2, RefreshCw } from '@lucide/vue'
import AppDialog from '../../components/AppDialog.vue'
import PagePagination from '../../components/PagePagination.vue'
import { request, message } from '../../lib/http'
import { dateLabel, imageUrl, projectPath, type Page, type Project } from '../projects/api'
import AnnotationCanvas from '../annotations/AnnotationCanvas.vue'
import DatasetCreateDialog from './DatasetCreateDialog.vue'
import DatasetReportView from './DatasetReport.vue'
import { splitLabels, type DatasetImage, type DatasetVersion } from './api'

const props = defineProps<{ project: Project }>()
const route = useRoute()
const emit = defineEmits<{ changed: [] }>()
const notices = useMessage()
const versions = ref<DatasetVersion[]>([]),
  total = ref(0),
  page = ref(1),
  pageSize = ref(20),
  loading = ref(false),
  error = ref('')
const selected = ref<DatasetVersion | null>(null),
  createBase = ref<DatasetVersion | null>(null),
  creating = ref(false),
  removing = ref(false),
  deleting = ref(false),
  deleteError = ref('')
const images = ref<DatasetImage[]>([]),
  imageTotal = ref(0),
  imagePage = ref(1),
  imagePageSize = ref(48),
  split = ref(''),
  imageLoading = ref(false),
  imageError = ref(''),
  preview = ref<DatasetImage | null>(null)
const exporting = ref(false),
  exportError = ref('')
const base = () => `${projectPath(props.project.id)}/datasets`
let imageController: AbortController | undefined,
  exportController: AbortController | undefined,
  disposed = false
const frozenBoxes = computed(
  () =>
    preview.value?.objects.map((box) => ({
      ...box,
      id: box.id.replaceAll('-', ''),
      category_id: box.category_id.replaceAll('-', ''),
    })) ?? [],
)
async function load(target = 1) {
  loading.value = true
  error.value = ''
  try {
    const result = await request<Page<DatasetVersion>>(
      `${base()}?page=${target}&page_size=${pageSize.value}`,
    )
    if (disposed) return
    versions.value = result.items
    total.value = result.total
    page.value = target
    if (!selected.value && result.items[0]) await select(result.items[0])
  } catch (cause) {
    if (!disposed) error.value = message(cause)
  } finally {
    loading.value = false
  }
}
function create(version: DatasetVersion | null = null) {
  createBase.value = version
  creating.value = true
}
async function created(version: DatasetVersion) {
  creating.value = false
  notices.success('数据集版本已固定')
  await select(version)
  await load()
  emit('changed')
}
async function select(version: DatasetVersion) {
  selected.value = version
  split.value = ''
  preview.value = null
  exportError.value = ''
  await loadImages()
}
async function loadImages(target = 1) {
  if (!selected.value) return
  imageController?.abort()
  const controller = new AbortController()
  imageController = controller
  imageLoading.value = true
  imageError.value = ''
  images.value = []
  try {
    const result = await request<Page<DatasetImage>>(
      `${base()}/${selected.value.id}/images?split=${split.value}&page=${target}&page_size=${imagePageSize.value}`,
      { signal: controller.signal },
    )
    if (controller.signal.aborted || disposed) return
    images.value = result.items
    imageTotal.value = result.total
    imagePage.value = target
  } catch (cause) {
    if (!controller.signal.aborted) imageError.value = message(cause)
  } finally {
    if (!controller.signal.aborted) imageLoading.value = false
  }
}
function confirmRemove() {
  removing.value = true
  deleteError.value = ''
}
async function remove() {
  if (!selected.value || deleting.value) return
  deleting.value = true
  deleteError.value = ''
  try {
    await request(`${base()}/${selected.value.id}`, { method: 'DELETE' })
    selected.value = null
    removing.value = false
    notices.success('版本已删除，工作区图片和标注保留')
    await load()
    emit('changed')
  } catch (cause) {
    deleteError.value = message(cause)
  } finally {
    deleting.value = false
  }
}
async function exportVersion() {
  if (!selected.value || exporting.value) return
  const id = selected.value.id
  exporting.value = true
  exportError.value = ''
  exportController = new AbortController()
  try {
    const response = await fetch(`/api${base()}/${id}/export`, {
      signal: AbortSignal.any([exportController.signal, AbortSignal.timeout(600000)]),
    })
    if (!response.ok) {
      const data: unknown = await response.json().catch(() => null)
      throw new Error(
        data && typeof data === 'object' && 'message' in data && typeof data.message === 'string'
          ? data.message
          : '导出失败，请稍后重试',
      )
    }
    const blob = await response.blob()
    if (disposed) return
    const url = URL.createObjectURL(blob),
      link = document.createElement('a')
    link.href = url
    link.download = `dataset-${id}.zip`
    link.click()
    setTimeout(() => URL.revokeObjectURL(url), 10000)
    notices.success('数据包已生成，包含固定类别、图片和标注')
  } catch (cause) {
    if (!disposed) exportError.value = message(cause)
  } finally {
    exporting.value = false
  }
}
onMounted(async () => {
  await load()
  if (typeof route.query.version === 'string') {
    try {
      const version = await request<DatasetVersion>(
        `${base()}/${encodeURIComponent(route.query.version)}`,
      )
      if (!disposed) await select(version)
    } catch (cause) {
      if (!disposed) error.value = message(cause)
    }
  }
})
onUnmounted(() => {
  disposed = true
  imageController?.abort()
  exportController?.abort()
})
</script>
<template>
  <div class="panel-heading">
    <div>
      <h2>数据集版本</h2>
      <p>固定图片、标注、类别及数据划分，后续修改工作区不会改变已创建的版本。</p>
    </div>
    <div class="project-header-actions">
      <NButton :loading="loading" @click="load(page)"><RefreshCw :size="14" />刷新</NButton
      ><NButton v-if="!project.archived" type="primary" @click="create()"
        ><Plus :size="15" />创建版本</NButton
      >
    </div>
  </div>
  <NAlert v-if="error" type="error" :show-icon="false" class="feedback" role="alert">{{
    error
  }}</NAlert>
  <div v-if="!loading && !versions.length && !error" class="empty-state">
    <h2>还没有数据集版本</h2>
    <p>先完成标注，再检查数据并创建第一个版本。</p>
    <NButton v-if="!project.archived" @click="create()">创建第一个版本</NButton>
  </div>
  <div v-if="versions.length" class="table-wrap">
    <NTable :bordered="false" size="small"
      ><thead>
        <tr>
          <th>版本名称</th>
          <th>图片 / 目标</th>
          <th>训练 / 验证 / 测试</th>
          <th>创建日期</th>
          <th>操作</th>
        </tr>
      </thead>
      <tbody>
        <tr
          v-for="version in versions"
          :key="version.id"
          :class="{ 'dataset-active-row': selected?.id === version.id }"
        >
          <td>
            <strong>{{ version.name }}</strong
            ><small class="dataset-description">{{ version.description }}</small>
          </td>
          <td>{{ version.report.total }} / {{ version.report.objects }}</td>
          <td>
            {{ version.report.splits.train }} / {{ version.report.splits.val }} /
            {{ version.report.splits.test }}
          </td>
          <td>{{ dateLabel(version.created_at) }}</td>
          <td><NButton text type="primary" @click="select(version)">查看版本</NButton></td>
        </tr>
      </tbody></NTable
    >
  </div>
  <PagePagination
    v-if="total"
    :page="page"
    :page-size="pageSize"
    :total="total"
    :busy="loading"
    @change="load"
    @size-change="
      ($event) => {
        pageSize = $event
        load(1)
      }
    "
  />
  <section v-if="selected" class="dataset-detail">
    <div class="panel-heading">
      <div>
        <h2>{{ selected.name }} <span class="tag">固定快照</span></h2>
        <p>以下统计和标注属于此版本，按创建时内容展示。</p>
      </div>
      <div class="project-header-actions">
        <RouterLink
          v-if="!project.archived"
          v-slot="{ href, navigate }"
          custom
          :to="`/projects/${project.id}/training?dataset=${selected.id}`"
          ><NButton tag="a" type="primary" :href="href" @click="navigate"
            >用于训练</NButton
          ></RouterLink
        >
        <NButton v-if="!project.archived" @click="create(selected)">创建迭代版本</NButton
        ><NButton :loading="exporting" :disabled="exporting" @click="exportVersion"
          ><Download :size="14" />导出 YOLO</NButton
        ><NButton v-if="!project.archived" :disabled="exporting" @click="confirmRemove"
          ><Trash2 :size="14" />删除版本</NButton
        >
      </div>
    </div>
    <NAlert v-if="exportError" type="error" :show-icon="false" class="feedback" role="alert">{{
      exportError
    }}</NAlert>
    <p v-if="exporting" class="muted" role="status">正在核验原图并打包，请保持页面打开…</p>
    <DatasetReportView :report="selected.report" :iteration="!!selected.base_version_id" />
    <div class="panel-heading subheading">
      <h2>
        版本图片 <span class="count">{{ imageTotal }}</span>
      </h2>
      <NSelect
        v-model:value="split"
        class="dataset-split-filter"
        aria-label="版本集合筛选"
        :options="[
          { label: '全部集合', value: '' },
          ...Object.entries(splitLabels).map(([value, label]) => ({ value, label })),
        ]"
        @update:value="loadImages()"
      />
    </div>
    <NAlert v-if="imageError" type="error" :show-icon="false" role="alert"
      >{{ imageError }}<NButton @click="loadImages()">重试</NButton></NAlert
    >
    <div v-if="imageLoading" class="loading-state">正在加载版本图片…</div>
    <div v-else class="image-grid is-compact">
      <button
        v-for="item in images"
        :key="item.id"
        class="dataset-image-card"
        :aria-label="`查看版本图片 ${item.filename}`"
        @click="preview = item"
      >
        <img
          :src="imageUrl(project.id, item.id, 'thumbnail')"
          :alt="item.filename"
          loading="lazy"
        /><strong>{{ item.filename }}</strong
        ><small>{{ splitLabels[item.split] }} · {{ item.objects.length }} 个目标</small>
      </button>
    </div>
    <PagePagination
      v-if="imageTotal"
      :page="imagePage"
      :page-size="imagePageSize"
      :total="imageTotal"
      :busy="imageLoading"
      @change="loadImages"
      @size-change="
        ($event) => {
          imagePageSize = $event
          loadImages(1)
        }
      "
    />
  </section>
  <DatasetCreateDialog
    v-if="creating"
    :project-id="project.id"
    :base="createBase"
    @close="creating = false"
    @created="created"
  />
  <AppDialog
    v-if="removing && selected"
    title="删除数据集版本"
    :busy="deleting"
    @close="removing = false"
    ><div class="dialog-body">
      <p>确定删除「{{ selected.name }}」？工作区图片和标注会保留，此版本快照将不可恢复。</p>
      <p class="muted">已被后续版本作为基础的版本不能删除。</p>
      <NAlert v-if="deleteError" type="error" :show-icon="false" role="alert">{{
        deleteError
      }}</NAlert>
    </div>
    <footer class="dialog-footer">
      <NButton :disabled="deleting" @click="removing = false">保留版本</NButton
      ><NButton type="error" :loading="deleting" :disabled="deleting" @click="remove"
        >确认删除版本</NButton
      >
    </footer></AppDialog
  >
  <AppDialog
    v-if="preview && selected"
    :title="`${selected.name} · ${preview.filename}`"
    wide
    @close="preview = null"
    ><div class="dataset-snapshot-canvas">
      <AnnotationCanvas
        :src="imageUrl(project.id, preview.id, 'original')"
        :width="preview.width"
        :height="preview.height"
        :boxes="frozenBoxes"
        :categories="selected.report.categories"
        category=""
        selected=""
        readonly
      />
    </div>
    <p class="dataset-snapshot-caption">
      {{ splitLabels[preview.split] }} · 标注修订 {{ preview.revision }} ·
      {{
        preview.state === 'empty' ? '已确认无目标' : `${preview.objects.length} 个目标`
      }}，此处仅查看版本快照。
    </p></AppDialog
  >
</template>
