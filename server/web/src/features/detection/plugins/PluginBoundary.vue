<script setup lang="ts">
import { onErrorCaptured, ref } from 'vue'
import { NAlert } from 'naive-ui'

const emit = defineEmits<{ failed: [] }>()
const failed = ref(false)
onErrorCaptured(() => {
  failed.value = true
  emit('failed')
  return false
})
</script>
<template>
  <NAlert v-if="failed" type="error" :show-icon="false" role="alert">
    场景界面发生异常，已停止展示。请关闭配置后重试或更新插件界面。会话控制仍然可用。
  </NAlert>
  <slot v-else />
</template>
