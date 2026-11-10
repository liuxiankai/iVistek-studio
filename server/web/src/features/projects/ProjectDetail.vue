<script setup lang="ts">
import { NButton, NAlert, useMessage } from 'naive-ui'
import { computed, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { Pencil, Archive, RotateCcw, Images, Tags, Upload, FolderOpen, Clock3 } from '@lucide/vue'
import AppDialog from '../../components/AppDialog.vue'
import { message, request } from '../../lib/http'
import { dateLabel, getProject, projectPath, type Project } from './api'
import { rememberProject } from './navigation'
import ProjectTabs from './ProjectTabs.vue'
import ProjectForm from './ProjectForm.vue'
import CategoriesPanel from './CategoriesPanel.vue'
import ImagesPanel from './ImagesPanel.vue'
import ImportsPanel from './ImportsPanel.vue'
import QualityPanel from '../annotations/QualityPanel.vue'
import DatasetsPanel from '../datasets/DatasetsPanel.vue'
import TrainingPanel from '../training/TrainingPanel.vue'
import ValidationPanel from '../validation/ValidationPanel.vue'

const route = useRoute()
const notices = useMessage()
const project = ref<Project | null>(null),
  error = ref(''),
  loading = ref(true),
  editing = ref(false),
  archiveDialog = ref(false),
  busy = ref(false),
  archiveError = ref('')
const tab = computed(() => String(route.params.tab || 'images'))
function openArchive() {
  archiveDialog.value = true
  archiveError.value = ''
}
function saved(value: Project) {
  project.value = value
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
    if (String(route.params.projectId) === id) error.value = message(cause)
  } finally {
    if (String(route.params.projectId) === id) loading.value = false
  }
}
async function archive() {
  if (!project.value || busy.value) return
  busy.value = true
  archiveError.value = ''
  try {
    project.value = await request<Project>(`${projectPath(project.value.id)}/archive`, {
      method: 'PUT',
      body: JSON.stringify({ archived: !project.value.archived }),
    })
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
  () => void load(),
  { immediate: true },
)
</script>
<template>
  <NAlert v-if="error" class="feedback" type="error" :show-icon="false" role="alert"
    >{{ error }} <NButton @click="load()">重试</NButton></NAlert
  >
  <div v-if="loading" class="loading-state">正在加载项目…</div>
  <template v-else-if="project">
    <header class="page-header project-header">
      <div>
        <div class="project-title">
          <span class="project-avatar"><FolderOpen :size="22" /></span>
          <h1>
            {{ project.name }}
            <span class="tag">{{ project.archived ? '已归档' : '目标检测' }}</span>
          </h1>
        </div>
        <div class="project-metadata">
          <span><Images :size="13" />{{ project.image_count.toLocaleString() }} 张图片</span>
          <span><Tags :size="13" />{{ project.category_count }} 个类别</span>
          <span><Clock3 :size="13" />更新于 {{ dateLabel(project.updated_at) }}</span>
        </div>
        <p v-if="project.description" class="project-description-line">{{ project.description }}</p>
      </div>
      <div class="project-header-actions">
        <RouterLink
          v-if="project.image_count"
          v-slot="{ href, navigate }"
          custom
          :to="`/projects/${project.id}/annotate`"
          ><NButton tag="a" type="primary" size="small" :href="href" @click="navigate"
            ><Pencil :size="14" />{{ project.archived ? '查看标注' : '开始标注' }}</NButton
          ></RouterLink
        >
        <RouterLink
          v-if="!project.archived && tab !== 'imports'"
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
    <NAlert v-if="project.archived" type="info" class="feedback" :show-icon="false">
      此项目已归档，图片和类别仍可查看。需要继续编辑时，可在项目设置中恢复。
    </NAlert>
    <div class="project-workspace">
      <ProjectTabs v-if="tab !== 'images'" :project-id="project.id" :tab="tab" />
      <div class="project-content">
        <ImagesPanel
          v-if="tab === 'images'"
          :key="`${project.id}-images`"
          :project="project"
          @changed="load(true)"
          ><template #navigation><ProjectTabs :project-id="project.id" :tab="tab" /></template
        ></ImagesPanel>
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
        <div v-else class="settings-panels">
          <section class="settings-card">
            <div>
              <h2>项目信息</h2>
              <p>调整项目名称与说明。项目任务类型创建后保持固定。</p>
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
        </div>
      </div>
    </div>
    <ProjectForm v-if="editing" :project="project" @close="editing = false" @saved="saved" />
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
