<script setup lang="ts">
import { computed, ref } from 'vue'
import { Image as ImageIcon } from '@lucide/vue'
import { imageUrl, type Project } from './api'
const props = defineProps<{ project: Project }>()
const src = computed(() =>
  props.project.cover_image_id
    ? imageUrl(props.project.id, props.project.cover_image_id, 'thumbnail')
    : '',
)
const failed = ref('')
</script>
<template>
  <span class="project-cover" aria-hidden="true">
    <img
      v-if="src && failed !== src"
      :key="src"
      :src="src"
      alt=""
      loading="lazy"
      @error="failed = src"
    />
    <ImageIcon v-else :size="24" />
  </span>
</template>
<style scoped>
.project-cover {
  display: grid;
  place-items: center;
  overflow: hidden;
  border-radius: 5px;
  background: var(--surface-soft);
  color: var(--muted);
}
.project-cover img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
}
</style>
