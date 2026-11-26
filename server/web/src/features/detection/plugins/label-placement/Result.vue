<script setup lang="ts">
import { computed } from 'vue'
import { NTag } from 'naive-ui'
import type { DetectionResult } from '../../api'
import { checks } from '../image-inspection'
const props = defineProps<{
  scene?: DetectionResult['scene']
  completed: boolean
  historical: boolean
}>()
const items = computed(() => checks(props.scene?.details?.checks) ?? [])
</script>
<template>
  <div class="label-checks">
    <div v-for="item in items" :key="item.name" class="check">
      <header>
        <strong>{{ item.name }}</strong
        ><NTag
          size="small"
          :bordered="false"
          :type="item.status === 'pass' ? 'success' : item.status === 'fail' ? 'error' : 'warning'"
          >{{ item.status === 'pass' ? '通过' : item.status === 'fail' ? '异常' : '待确认' }}</NTag
        >
      </header>
      <p>{{ item.message }}</p>
    </div>
  </div>
</template>
<style scoped>
.check {
  padding: 14px 0;
  border-bottom: 1px solid var(--border);
}
header {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  font-size: 13px;
}
p {
  margin: 8px 0 0;
  color: var(--muted);
  font-size: 12px;
  line-height: 1.7;
}
</style>
