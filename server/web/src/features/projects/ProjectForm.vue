<script setup lang="ts">
import {
  NButton,
  NAlert,
  NInput,
  NSelect,
  NForm,
  NFormItem,
  useMessage,
  type FormInst,
  type FormRules,
} from 'naive-ui'
import { reactive, ref } from 'vue'
import AppDialog from '../../components/AppDialog.vue'
import { message, request } from '../../lib/http'
import { projectPath, type Project, type ProjectInput } from './api'

const props = defineProps<{ project?: Project }>()
const emit = defineEmits<{ close: []; saved: [project: Project] }>()
const values = reactive<ProjectInput>({
  name: props.project?.name ?? '',
  description: props.project?.description ?? '',
  task: 'detect',
})
const busy = ref(false)
const error = ref('')
const form = ref<FormInst>()
const notices = useMessage()
const rules: FormRules = {
  name: { required: true, whitespace: true, message: '请输入项目名称', trigger: ['input', 'blur'] },
}
async function save() {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    try {
      await form.value?.validate()
    } catch {
      return
    }
    const result = await request<Project>(
      props.project ? projectPath(props.project.id) : '/projects',
      { method: props.project ? 'PUT' : 'POST', body: JSON.stringify(values) },
    )
    notices.success(props.project ? '项目已更新' : '项目已创建')
    emit('saved', result)
  } catch (cause) {
    error.value = message(cause)
  } finally {
    busy.value = false
  }
}
</script>
<template>
  <AppDialog :title="project ? '编辑项目' : '创建项目'" :busy="busy" @close="emit('close')">
    <NForm
      ref="form"
      :model="values"
      :rules="rules"
      :disabled="busy"
      label-placement="top"
      @submit.prevent="save"
    >
      <div class="dialog-body">
        <NFormItem label="项目名称" path="name">
          <NInput
            v-model:value="values.name"
            :input-props="{ 'aria-label': '项目名称', autofocus: true }"
            :maxlength="80"
            placeholder="例如：制动阀零件检测"
          />
        </NFormItem>
        <NFormItem label="任务类型">
          <div class="field-stack">
            <NSelect
              value="detect"
              :options="[{ label: '目标检测', value: 'detect' }]"
              disabled
            /><small class="muted">识别图片中的目标类别和位置。</small>
          </div>
        </NFormItem>
        <NFormItem label="项目说明" :show-feedback="false">
          <NInput
            v-model:value="values.description"
            type="textarea"
            :input-props="{ 'aria-label': '项目说明' }"
            :maxlength="1000"
            :autosize="{ minRows: 3, maxRows: 6 }"
            placeholder="描述数据来源、检测目标或使用场景（选填）"
            show-count
          />
        </NFormItem>
        <NAlert v-if="error" class="feedback" type="error" :show-icon="false" role="alert">{{
          error
        }}</NAlert>
      </div>
      <footer class="dialog-footer">
        <NButton :disabled="busy" @click="emit('close')">取消</NButton
        ><NButton attr-type="submit" type="primary" :loading="busy" :disabled="busy">
          {{ busy ? '正在保存…' : project ? '保存修改' : '创建项目' }}
        </NButton>
      </footer>
    </NForm>
  </AppDialog>
</template>
