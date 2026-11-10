<script setup lang="ts">
import { ref } from 'vue'
import { NAlert, NButton, useMessage } from 'naive-ui'
import AppDialog from '../../components/AppDialog.vue'
import { message, request } from '../../lib/http'
import { categoryLabel, projectPath, type Category } from './api'
const props = defineProps<{ projectId: string; category: Category }>()
const emit = defineEmits<{ close: []; deleted: [id: string] }>()
const busy = ref(false),
  error = ref('')
const notices = useMessage()
async function remove() {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    await request(`${projectPath(props.projectId)}/categories/${props.category.id}`, {
      method: 'DELETE',
    })
    notices.success('类别已删除')
    emit('deleted', props.category.id)
  } catch (cause) {
    error.value = message(cause)
  } finally {
    busy.value = false
  }
}
</script>
<template>
  <AppDialog title="删除类别" :busy="busy" @close="emit('close')">
    <div class="dialog-body">
      <p>确定删除「{{ categoryLabel(category) }}」？</p>
      <p class="muted">
        已被标注或数据集版本使用的类别不能删除。请先处理相关引用，也可以保留类别并修改说明。
      </p>
      <NAlert v-if="error" class="feedback" type="error" :show-icon="false" role="alert">{{
        error
      }}</NAlert>
    </div>
    <footer class="dialog-footer">
      <NButton :disabled="busy" @click="emit('close')">保留类别</NButton
      ><NButton type="error" :loading="busy" :disabled="busy" @click="remove">确认删除类别</NButton>
    </footer>
  </AppDialog>
</template>
