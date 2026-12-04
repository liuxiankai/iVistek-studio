<script setup lang="ts">
import { computed } from 'vue'
import type { Project } from './api'
import ProjectCover from './ProjectCover.vue'
import { platformAdmin } from '../accounts/session'
import { projectSections, projectSection } from './sections'
const props = defineProps<{ project: Project; tab: string }>()
const current = computed(() => projectSection(props.tab))
</script>
<template>
  <div class="project-navigation">
    <div class="project-identity">
      <ProjectCover :project="project" />
      <span>{{ project.archived ? '已归档 · 目标检测' : '目标检测' }}</span>
      <h1 :title="project.name">{{ project.name }}</h1>
    </div>
    <nav class="project-tabs" aria-label="项目导航">
      <RouterLink
        v-for="item in projectSections.filter((s) => platformAdmin || s.id !== 'ai-tasks')"
        :key="item.id"
        :to="`/projects/${project.id}/${item.tab}`"
        :class="{ active: current?.id === item.id }"
        :aria-current="current?.id === item.id ? 'true' : undefined"
      >
        <component :is="item.icon" :size="14" />{{ item.name }}
      </RouterLink>
    </nav>
    <slot />
  </div>
</template>
