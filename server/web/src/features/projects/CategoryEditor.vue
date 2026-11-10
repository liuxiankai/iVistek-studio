<script setup lang="ts">
import { computed, ref } from 'vue'
import { NAlert, NButton, NColorPicker, NForm, NFormItem, NInput, useMessage } from 'naive-ui'
import AppDialog from '../../components/AppDialog.vue'
import { message, request } from '../../lib/http'
import { projectPath, type Category } from './api'
import { categoryPalette, unusedCategoryColor } from './categoryColors'
const props = defineProps<{
  projectId: string
  category?: Category | null
  categories: Category[]
}>()
const emit = defineEmits<{ close: []; saved: [category: Category] }>()
const notices = useMessage()
const usedColors = computed(
  () =>
    new Set(
      props.categories
        .filter((item) => item.id !== props.category?.id)
        .map((item) => item.color.toLowerCase()),
    ),
)
const swatches = computed(() =>
  categoryPalette.filter((value) => !usedColors.value.has(value)).slice(0, 6),
)
const name = ref(props.category?.name ?? ''),
  description = ref(props.category?.description ?? ''),
  color = ref(props.category?.color ?? unusedCategoryColor(usedColors.value))
const busy = ref(false),
  error = ref('')
const valid = computed(() => /^[A-Za-z0-9][A-Za-z0-9_-]{0,59}$/.test(name.value.trim()))
async function save() {
  if (busy.value) return
  if (
    usedColors.value.has(color.value.toLowerCase()) &&
    color.value.toLowerCase() !== props.category?.color.toLowerCase()
  ) {
    error.value = '此颜色已被其他类别使用，请选择不同的颜色。'
    return
  }
  if (!valid.value) {
    error.value =
      '类别标识需以英文字母或数字开头，仅支持英文字母、数字、下划线和短横线，最多 60 个字符。'
    return
  }
  busy.value = true
  error.value = ''
  try {
    const result = await request<Category>(
      `${projectPath(props.projectId)}/categories${props.category ? `/${props.category.id}` : ''}`,
      {
        method: props.category ? 'PUT' : 'POST',
        body: JSON.stringify({
          name: name.value.trim(),
          description: description.value.trim(),
          color: color.value,
        }),
      },
    )
    notices.success(props.category ? '类别已更新' : '类别已添加')
    emit('saved', result)
  } catch (cause) {
    error.value = message(cause)
  } finally {
    busy.value = false
  }
}
</script>
<template>
  <AppDialog :title="category ? '编辑类别' : '添加类别'" :busy="busy" @close="emit('close')">
    <NForm :disabled="busy" label-placement="top" @submit.prevent="save">
      <div class="dialog-body">
        <NFormItem label="类别标识" required
          ><NInput
            v-model:value="name"
            :input-props="{ 'aria-label': '类别标识' }"
            :maxlength="60"
            placeholder="例如：person、cat、A01、seal_ring"
        /></NFormItem>
        <p class="category-field-help">
          用于训练类别名称和模型输出，项目内唯一，不区分大小写；支持字母、数字、下划线和短横线。
        </p>
        <NFormItem label="中文说明"
          ><NInput
            v-model:value="description"
            :input-props="{ 'aria-label': '中文说明' }"
            :maxlength="200"
            placeholder="例如：人员、猫、阀体、密封圈"
        /></NFormItem>
        <NFormItem label="显示颜色" :show-feedback="false"
          ><NColorPicker
            v-model:value="color"
            :disabled="busy"
            :modes="['hex']"
            :show-alpha="false"
            :actions="['confirm']"
            :swatches="swatches"
            :to="false"
            aria-label="选择类别颜色"
        /></NFormItem>
        <p class="category-field-help">默认分配未使用的颜色；快捷色板已隐藏其他类别使用的颜色。</p>
        <NAlert v-if="error" type="error" class="feedback" :show-icon="false" role="alert">{{
          error
        }}</NAlert>
      </div>
      <footer class="dialog-footer">
        <NButton :disabled="busy" @click="emit('close')">取消</NButton
        ><NButton
          type="primary"
          attr-type="submit"
          :loading="busy"
          :disabled="busy || !name.trim()"
          >{{ busy ? '正在保存…' : '保存类别' }}</NButton
        >
      </footer>
    </NForm>
  </AppDialog>
</template>
