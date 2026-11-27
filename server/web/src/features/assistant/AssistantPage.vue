<script setup lang="ts">
import { useRoute, useRouter } from 'vue-router'
import { computed, ref, watch } from 'vue'
import { getProject } from '../projects/api'
import AssistantPanel from './AssistantPanel.vue'
const route = useRoute(),
  router = useRouter()
const projectId = computed(() =>
  typeof route.query.project === 'string' ? route.query.project : '',
)
const images = computed(() =>
  projectId.value && typeof route.query.images === 'string'
    ? route.query.images.split(',').filter(Boolean).slice(0, 50)
    : [],
)
const projectName = ref('')
watch(
  projectId,
  async (id) => {
    projectName.value = ''
    if (!id) return
    try {
      const project = await getProject(id)
      if (projectId.value === id) projectName.value = project.name
    } catch {
      if (projectId.value === id) projectName.value = '项目不可用，请清除上下文后重新选择'
    }
  },
  { immediate: true },
)
function selected(id: string) {
  if (route.query.conversation !== id)
    void router.replace({ query: { ...route.query, conversation: id } })
}
function clearContext() {
  void router.replace({ query: { ...route.query, project: undefined, images: undefined } })
}
</script>
<template>
  <header class="page-header assistant-page-heading">
    <div>
      <h1>AI 助手</h1>
      <p>项目洞察与模型开发助手</p>
    </div>
  </header>
  <div class="assistant-workspace">
    <AssistantPanel
      :context-project-id="projectId"
      :context-project-name="projectName"
      :images="images"
      :initial-thread="typeof route.query.conversation === 'string' ? route.query.conversation : ''"
      full
      @thread="selected"
      @clear-context="clearContext"
    />
  </div>
</template>
<style scoped>
.assistant-workspace {
  min-width: 0;
}
.assistant-page-heading {
  margin-bottom: 18px;
}
.assistant-page-heading h1 {
  font-size: 22px;
}
.assistant-page-heading p {
  font-size: 12px;
  margin-top: 4px;
}
</style>
