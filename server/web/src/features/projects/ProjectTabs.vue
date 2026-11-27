<script setup lang="ts">
import { computed } from 'vue'
import { projectSections, projectSection } from './sections'
const props = defineProps<{ projectId: string; tab: string }>()
const current = computed(() => projectSection(props.tab))
</script>
<template>
  <div class="project-navigation">
    <nav class="project-tabs" aria-label="项目导航">
      <RouterLink
        v-for="item in projectSections"
        :key="item.id"
        :to="`/projects/${projectId}/${item.tab}`"
        :class="{ active: current?.id === item.id }"
        :aria-current="current?.id === item.id ? 'true' : undefined"
      >
        <component :is="item.icon" :size="14" />{{ item.name }}
      </RouterLink>
    </nav>
    <nav v-if="current?.pages.length" class="project-subnav" :aria-label="`${current.name}导航`">
      <RouterLink
        v-for="page in current.pages"
        :key="page.tab"
        :to="`/projects/${projectId}/${page.tab}`"
        :class="{ active: tab === page.tab }"
        :aria-current="tab === page.tab ? 'page' : undefined"
        >{{ page.name }}</RouterLink
      >
    </nav>
  </div>
</template>
<style scoped>
.project-navigation {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-width: 0;
  width: 100%;
}
.project-subnav {
  display: flex;
  gap: 6px;
}
.project-subnav a {
  padding: 6px 14px;
  border-radius: 6px;
  font-size: 13px;
  color: var(--muted);
}
.project-subnav a:hover {
  background: var(--surface-soft);
}
.project-subnav a.active {
  color: var(--accent);
  background: var(--accent-soft);
  font-weight: 600;
}
</style>
