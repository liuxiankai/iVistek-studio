<script setup lang="ts">
import { NButton, NButtonGroup, NAlert, NInput, NInputGroup } from 'naive-ui'
import { onUnmounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { Plus, Search, FolderOpen, ArrowRight, Images, Tags, Upload } from '@lucide/vue'
import PagePagination from '../../components/PagePagination.vue'
import { message, request } from '../../lib/http'
import ProjectForm from './ProjectForm.vue'
import ProjectTransferDialog from './ProjectTransferDialog.vue'
import { dateLabel, type Page, type Project } from './api'

const router = useRouter()
const importing = ref(false)
const search = ref(''),
  archived = ref(false),
  page = ref(1),
  pageSize = ref(12)
const projects = ref<Project[]>([]),
  total = ref(0),
  loading = ref(false),
  error = ref(''),
  creating = ref(false)
let controller: AbortController | undefined
async function load() {
  controller?.abort()
  const current = new AbortController()
  controller = current
  loading.value = true
  error.value = ''
  try {
    const query = new URLSearchParams({
      search: search.value.trim(),
      archived: String(archived.value),
      page: String(page.value),
      page_size: String(pageSize.value),
    })
    const result = await request<Page<Project>>(`/projects?${query}`, { signal: current.signal })
    if (current.signal.aborted) return
    projects.value = result.items
    total.value = result.total
  } catch (cause) {
    if (!current.signal.aborted) {
      projects.value = []
      error.value = message(cause)
    }
  } finally {
    if (!current.signal.aborted) loading.value = false
  }
}
function filter() {
  if (page.value !== 1) page.value = 1
  else void load()
}
function setArchived(value: boolean) {
  page.value = 1
  archived.value = value
}
function saved(project: Project) {
  creating.value = false
  void router.push(`/projects/${project.id}/images`)
}
watch([page, pageSize, archived], () => void load(), { immediate: true })
onUnmounted(() => controller?.abort())
</script>
<template>
  <header class="page-header">
    <div>
      <h1>项目管理</h1>
      <p>组织现场图片与标注类别，管理每个检测项目。</p>
    </div>
    <div class="project-header-actions">
      <NButton @click="importing = true"><Upload :size="17" />导入项目</NButton>
      <NButton type="primary" @click="creating = true"><Plus :size="17" />创建项目</NButton>
    </div>
  </header>
  <div class="toolbar project-list-toolbar">
    <div class="project-list-filter">
      <NButtonGroup aria-label="项目状态">
        <NButton
          :type="!archived ? 'primary' : 'default'"
          :secondary="!archived"
          :aria-pressed="!archived"
          @click="setArchived(false)"
        >
          进行中</NButton
        ><NButton
          :type="archived ? 'primary' : 'default'"
          :secondary="archived"
          :aria-pressed="archived"
          @click="setArchived(true)"
        >
          已归档
        </NButton>
      </NButtonGroup>
      <span v-if="!error && !loading" class="project-list-total">{{ total }} 个项目</span>
    </div>
    <form class="search-field" role="search" @submit.prevent="filter">
      <NInputGroup
        ><NInput
          v-model:value="search"
          :input-props="{ 'aria-label': '搜索项目' }"
          placeholder="搜索项目名称"
          :maxlength="80"
          ><template #prefix><Search :size="16" /></template></NInput
        ><NButton attr-type="submit">搜索</NButton></NInputGroup
      >
    </form>
  </div>
  <NAlert v-if="error" class="feedback" type="error" :show-icon="false" role="alert"
    >{{ error }} <NButton @click="load">重试</NButton></NAlert
  >
  <div v-if="loading" class="loading-state" role="status">正在加载项目…</div>
  <div v-else-if="!error && !projects.length" class="empty-state">
    <FolderOpen :size="38" :stroke-width="1.3" />
    <h2>{{ search ? '没有匹配的项目' : archived ? '暂无归档项目' : '从第一个项目开始' }}</h2>
    <p>
      {{
        search
          ? '试试其他名称，或清空搜索条件。'
          : archived
            ? '归档后的项目仍保留图片与类别，可随时恢复。'
            : '创建项目后，配置零件类别并导入现场图片。'
      }}
    </p>
    <NButton v-if="!search && !archived" type="primary" @click="creating = true">
      <Plus :size="16" />创建项目
    </NButton>
  </div>
  <div v-else-if="!error" class="project-grid">
    <RouterLink
      v-for="project in projects"
      :key="project.id"
      :to="`/projects/${project.id}/images`"
      class="project-card"
    >
      <div class="card-top">
        <span class="project-symbol"><FolderOpen :size="20" /></span>
        <h2 :title="project.name">{{ project.name }}</h2>
        <span class="tag">{{ project.archived ? '已归档' : '目标检测' }}</span>
      </div>
      <p class="project-description">{{ project.description || '暂无项目说明' }}</p>
      <div class="project-counts">
        <span
          ><Images :size="15" /><strong>{{ project.image_count.toLocaleString() }}</strong>
          张图片</span
        ><span
          ><Tags :size="15" /><strong>{{ project.category_count }}</strong> 个类别</span
        >
      </div>
      <footer>
        <span>更新于 {{ dateLabel(project.updated_at) }}</span
        ><span class="card-open">打开项目<ArrowRight :size="14" /></span>
      </footer>
    </RouterLink>
  </div>
  <PagePagination
    v-if="total > 0 && !error"
    :page="page"
    :page-size="pageSize"
    :total="total"
    :busy="loading"
    :max-page-size="60"
    @change="page = $event"
    @size-change="
      ($event) => {
        pageSize = $event
        page = 1
      }
    "
  />
  <ProjectForm v-if="creating" @close="creating = false" @saved="saved" />
  <ProjectTransferDialog v-if="importing" @close="importing = false" @changed="load" />
</template>
