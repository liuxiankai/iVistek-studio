<script setup lang="ts">
import { NButton, NAlert, NInput, useMessage } from 'naive-ui'
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  Pencil,
  Archive,
  RotateCcw,
  Images,
  Tags,
  Upload,
  Download,
  Clock3,
  Trash2,
  Settings2,
} from '@lucide/vue'
import AppDialog from '../../components/AppDialog.vue'
import { HttpError, message, request } from '../../lib/http'
import { dateLabel, getProject, projectPath, type Project } from './api'
import { rememberProject, forgetProject } from './navigation'
import { projectPageTitle, projectSection } from './sections'
import ProjectTabs from './ProjectTabs.vue'
import WorkspacePage from '../accounts/WorkspacePage.vue'
import { platformAdmin, managesProject } from '../accounts/session'
import ProjectForm from './ProjectForm.vue'
import ProjectTransferDialog from './ProjectTransferDialog.vue'
import CategoriesPanel from './CategoriesPanel.vue'
import ImagesPanel from './ImagesPanel.vue'
import RecycleBin from './RecycleBin.vue'
import ImportsPanel from './ImportsPanel.vue'
import QualityPanel from '../annotations/QualityPanel.vue'
import DatasetsPanel from '../datasets/DatasetsPanel.vue'
import TrainingPanel from '../training/TrainingPanel.vue'
import ValidationPanel from '../validation/ValidationPanel.vue'
import AIJobsPage from '../ai/AIJobsPage.vue'

const route = useRoute()
const router = useRouter()
const deleteDialog = ref(false),
  deleteName = ref(''),
  deleteError = ref(''),
  deleting = ref(false)
function openDelete() {
  deleteName.value = ''
  deleteError.value = ''
  deleteDialog.value = true
}
async function removeProject() {
  if (!project.value || deleting.value || deleteName.value !== project.value.name) return
  const id = project.value.id
  deleting.value = true
  deleteError.value = ''
  try {
    await request(`${projectPath(id)}`, {
      method: 'DELETE',
      body: JSON.stringify({ name: deleteName.value }),
    })
    forgetProject(id)
    deleteDialog.value = false
    notices.success('项目已删除，相关文件正在后台清理')
    await router.push('/projects')
  } catch (cause) {
    deleteError.value =
      cause instanceof HttpError && cause.status === 405
        ? '当前后端尚未加载项目删除功能，请在运行中的任务结束后重启平台服务。'
        : message(cause)
  } finally {
    deleting.value = false
  }
}
const exporting = ref(false)
const notices = useMessage()
const project = ref<Project | null>(null),
  error = ref(''),
  loading = ref(true),
  editing = ref(false),
  archiveDialog = ref(false),
  busy = ref(false),
  archiveError = ref('')
const lead = computed(() => !!project.value && managesProject(project.value))
const engineer = computed(() => lead.value || project.value?.access_role === 'engineer')
const tab = computed(() => String(route.params.tab || 'images'))
const section = computed(() => projectSection(tab.value))
function openArchive() {
  archiveDialog.value = true
  archiveError.value = ''
}
function saved(value: Project) {
  project.value = { ...value, access_role: project.value?.access_role }
  rememberProject(value)
  editing.value = false
}
async function load(quiet = false) {
  const id = String(route.params.projectId)
  if (!quiet) {
    loading.value = true
    error.value = ''
    project.value = null
  }
  try {
    const result = await getProject(id)
    if (String(route.params.projectId) === id) {
      project.value = result
      rememberProject(result)
      error.value = ''
    }
  } catch (cause) {
    if (String(route.params.projectId) === id) {
      error.value = message(cause)
      if (cause instanceof HttpError && [403, 404].includes(cause.status)) {
        project.value = null
        forgetProject(id)
      }
    }
  } finally {
    if (String(route.params.projectId) === id) loading.value = false
  }
}
async function archive() {
  if (!project.value || busy.value) return
  busy.value = true
  archiveError.value = ''
  try {
    const role = project.value.access_role
    project.value = await request<Project>(`${projectPath(project.value.id)}/archive`, {
      method: 'PUT',
      body: JSON.stringify({ archived: !project.value.archived }),
    })
    project.value.access_role = role
    notices.success(project.value.archived ? '项目已归档' : '项目已恢复')
    rememberProject(project.value)
    archiveDialog.value = false
  } catch (cause) {
    archiveError.value = message(cause)
  } finally {
    busy.value = false
  }
}
watch(
  () => route.params.projectId,
  () => {
    deleteDialog.value = false
    void load()
  },
  { immediate: true },
)
</script>
<template>
  <NAlert v-if="error" class="feedback" type="error" :show-icon="false" role="alert"
    >{{ error }} <NButton @click="load()">重试</NButton></NAlert
  >
  <div v-if="loading" class="loading-state">正在加载项目…</div>
  <template v-else-if="project">
    <div class="project-workspace">
      <ProjectTabs :project="project" :tab="tab">
        <div v-if="lead" class="project-utilities">
          <RouterLink v-slot="{ href, navigate }" custom :to="`/projects/${project.id}/settings`">
            <NButton
              tag="a"
              size="small"
              :href="href"
              :type="tab === 'settings' ? 'primary' : 'default'"
              secondary
              @click="navigate"
              ><Settings2 :size="14" />项目设置</NButton
            >
          </RouterLink>
          <NButton size="small" @click="exporting = true"><Download :size="14" />导出项目</NButton>
        </div>
      </ProjectTabs>
      <div class="project-content">
        <NAlert v-if="project.archived" type="info" class="feedback" :show-icon="false">
          此项目已归档，可在项目设置中恢复编辑。
        </NAlert>
        <header class="project-page-toolbar">
          <nav
            v-if="section?.pages.length"
            class="project-subnav"
            :aria-label="`${section.name}导航`"
          >
            <RouterLink
              v-for="page in section.pages"
              :key="page.tab"
              :to="`/projects/${project.id}/${page.tab}`"
              :class="{ active: tab === page.tab }"
              :aria-current="tab === page.tab ? 'page' : undefined"
              >{{ page.name }}</RouterLink
            >
          </nav>
          <h2 v-else-if="tab === 'settings'">{{ projectPageTitle(tab) }}</h2>
          <div v-if="section?.id === 'data'" class="project-header-actions">
            <RouterLink
              v-if="project.image_count"
              v-slot="{ href, navigate }"
              custom
              :to="`/projects/${project.id}/annotate`"
              ><NButton
                tag="a"
                :type="tab === 'images' || tab === 'quality' ? 'primary' : 'default'"
                size="small"
                :href="href"
                @click="navigate"
                ><Pencil :size="14" />{{
                  project.archived || project.access_role === 'viewer' ? '查看标注' : '开始标注'
                }}</NButton
              ></RouterLink
            >
            <RouterLink
              v-if="engineer && !project.archived && tab !== 'imports'"
              v-slot="{ href, navigate }"
              custom
              :to="`/projects/${project.id}/imports`"
            >
              <NButton tag="a" size="small" :href="href" @click="navigate"
                ><template #icon><Upload :size="14" /></template>导入数据</NButton
              >
            </RouterLink>
          </div>
        </header>
        <div :key="tab" class="page-enter">
          <RecycleBin v-if="tab === 'recycle-bin'" :project="project" @changed="load(true)" />
          <ImagesPanel
            v-else-if="tab === 'images'"
            :key="`${project.id}-images`"
            :project="project"
            @changed="load(true)"
          />
          <CategoriesPanel
            v-else-if="tab === 'categories'"
            :key="`${project.id}-categories`"
            :project="project"
            @changed="load(true)"
          />
          <ImportsPanel
            v-else-if="tab === 'imports'"
            :key="`${project.id}-imports`"
            :project="project"
            @changed="load(true)"
          />
          <QualityPanel
            v-else-if="tab === 'quality'"
            :key="`${project.id}-quality`"
            :project-id="project.id"
          />
          <DatasetsPanel
            v-else-if="tab === 'datasets'"
            :key="`${project.id}-datasets`"
            :project="project"
            @changed="load(true)"
          />
          <TrainingPanel
            v-else-if="tab === 'training'"
            :key="`${project.id}-training`"
            :project="project"
          />
          <ValidationPanel
            v-else-if="tab === 'validation'"
            :key="`${project.id}-validation`"
            :project="project"
          />
          <AIJobsPage
            v-else-if="tab === 'ai-tasks' && platformAdmin"
            :key="`${project.id}-ai`"
            :project="project"
            @saved="load(true)"
          />
          <div v-else-if="tab === 'settings' && lead" class="settings-panels">
            <WorkspacePage :project="project.id" />
            <section class="settings-card">
              <div>
                <h2>项目信息</h2>
                <p v-if="project.description">{{ project.description }}</p>
                <div class="settings-project-meta">
                  <span><Images :size="14" />{{ project.image_count }} 张图片</span
                  ><span><Tags :size="14" />{{ project.category_count }} 个类别</span
                  ><span><Clock3 :size="14" />更新于 {{ dateLabel(project.updated_at) }}</span>
                </div>
              </div>
              <NButton :disabled="project.archived" @click="editing = true">
                <Pencil :size="15" />编辑项目
              </NButton>
            </section>
            <section class="settings-card">
              <div>
                <h2>{{ project.archived ? '恢复项目' : '归档项目' }}</h2>
                <p>
                  {{
                    project.archived
                      ? '恢复后可以继续导入图片和维护类别。'
                      : '暂时结束的项目可以归档，保留全部数据并停止编辑。'
                  }}
                </p>
              </div>
              <NButton @click="openArchive">
                <component :is="project.archived ? RotateCcw : Archive" :size="15" />{{
                  project.archived ? '恢复项目' : '归档项目'
                }}
              </NButton>
            </section>
            <section class="settings-card">
              <div>
                <h2>删除项目</h2>
                <p>永久删除项目的图片、标注、数据集、模型和任务记录，无法恢复。</p>
              </div>
              <NButton type="error" secondary @click="openDelete"
                ><Trash2 :size="15" />删除项目</NButton
              >
            </section>
          </div>
        </div>
      </div>
    </div>
    <ProjectForm v-if="editing" :project="project" @close="editing = false" @saved="saved" />
    <AppDialog v-if="deleteDialog" title="删除项目" :busy="deleting" @close="deleteDialog = false">
      <div class="dialog-body">
        <NAlert type="warning" :show-icon="false">
          将永久删除「{{ project.name }}」及其 {{ project.image_count.toLocaleString() }} 张图片、
          {{ project.category_count }}
          个类别，以及标注、数据集、模型和项目任务记录。此操作无法撤销。
        </NAlert>
        <p>需要保留数据时，请先导出项目；模型权重需要单独下载。</p>
        <p>
          有未完成任务或检测方案仍引用此项目时，系统会阻止删除。训练节点的工作缓存不会随此次操作清理。
        </p>
        <label class="field">
          <span>输入项目名称「{{ project.name }}」确认</span>
          <NInput
            v-model:value="deleteName"
            :disabled="deleting"
            :input-props="{ 'aria-label': '确认删除的项目名称', autocomplete: 'off' }"
            :placeholder="project.name"
          />
        </label>
        <NAlert v-if="deleteError" class="feedback" type="error" :show-icon="false" role="alert">{{
          deleteError
        }}</NAlert>
      </div>
      <footer class="dialog-footer">
        <NButton :disabled="deleting" @click="deleteDialog = false">取消</NButton>
        <NButton
          type="error"
          :loading="deleting"
          :disabled="deleting || deleteName !== project.name"
          @click="removeProject"
          >永久删除</NButton
        >
      </footer>
    </AppDialog>
    <ProjectTransferDialog
      v-if="exporting"
      :key="project.id"
      :project="project"
      @close="exporting = false"
    />
    <AppDialog
      v-if="archiveDialog"
      :title="project.archived ? '恢复项目' : '归档项目'"
      :busy="busy"
      @close="archiveDialog = false"
      ><div class="dialog-body">
        <p>
          {{
            project.archived
              ? '恢复后，项目将回到进行中列表，可以继续编辑。'
              : '归档后项目变为只读，图片和类别都会保留，可随时恢复。'
          }}
        </p>
        <NAlert v-if="archiveError" class="feedback" type="error" :show-icon="false" role="alert">{{
          archiveError
        }}</NAlert>
      </div>
      <footer class="dialog-footer">
        <NButton :disabled="busy" @click="archiveDialog = false">取消</NButton
        ><NButton type="primary" :loading="busy" :disabled="busy" @click="archive">
          {{ busy ? '正在保存…' : '确认' }}
        </NButton>
      </footer></AppDialog
    >
  </template>
</template>
