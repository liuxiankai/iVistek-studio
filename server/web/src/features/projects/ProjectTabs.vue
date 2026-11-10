<script setup lang="ts">
import {
  Images,
  Tags,
  UploadCloud,
  Settings2,
  ListChecks,
  Layers,
  ChartNoAxesCombined,
  ScanSearch,
} from '@lucide/vue'
defineProps<{ projectId: string; tab: string }>()
const tabs = [
  { id: 'images', name: '图片数据', icon: Images },
  { id: 'categories', name: '标注类别', icon: Tags },
  { id: 'imports', name: '导入记录', icon: UploadCloud },
  { id: 'quality', name: '数据质量', icon: ListChecks },
  { id: 'datasets', name: '数据集版本', icon: Layers },
  { id: 'training', name: '模型训练', icon: ChartNoAxesCombined },
  { id: 'validation', name: '模型验证', icon: ScanSearch },
  { id: 'settings', name: '项目设置', icon: Settings2 },
]
</script>
<template>
  <nav class="project-tabs" aria-label="项目导航">
    <RouterLink
      v-for="item in tabs"
      :key="item.id"
      :to="`/projects/${projectId}/${item.id}`"
      :class="{ active: tab === item.id }"
      :aria-current="tab === item.id ? 'page' : undefined"
    >
      <component :is="item.icon" :size="14" />{{ item.name }}
    </RouterLink>
  </nav>
</template>
