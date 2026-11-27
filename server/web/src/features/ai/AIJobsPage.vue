<script setup lang="ts">
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { NButton } from 'naive-ui'
import type { Project } from '../projects/api'
import AIJobsDialog from './AIJobsDialog.vue'

defineProps<{ project: Project }>()
const emit = defineEmits<{ saved: [] }>()
const route = useRoute(),
  router = useRouter()
const jobId = computed(() => (typeof route.query.job === 'string' ? route.query.job : ''))
function selectJob(job: string) {
  if (job === jobId.value) return
  void router.replace({ query: { ...route.query, job: job || undefined } })
}
</script>
<template>
  <section aria-label="项目 AI 任务">
    <div class="ai-page-heading">
      <div>
        <h2>AI 任务</h2>
        <p class="section-note">
          查看处理进度、重试失败图片并审核候选。新任务从图片数据中选择图片创建。
        </p>
      </div>
      <RouterLink v-slot="{ href, navigate }" custom :to="`/projects/${project.id}/images`">
        <NButton tag="a" type="primary" :href="href" @click="navigate">选择图片创建任务</NButton>
      </RouterLink>
    </div>
    <AIJobsDialog
      :project-id="project.id"
      :image-ids="[]"
      :readonly="project.archived"
      embedded
      :initial-job="jobId"
      @selected-job="selectJob"
      @saved="emit('saved')"
    />
  </section>
</template>
<style scoped>
.ai-page-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 20px;
  margin-bottom: 20px;
}
.ai-page-heading h2 {
  font-size: 18px;
}
</style>
