<script setup lang="ts">
import { managesProject, platformAdmin } from '../accounts/session'
import { NButton, NAlert, NTable } from 'naive-ui'
import { onMounted, ref } from 'vue'
import { Plus, Pencil, Tags, Trash2 } from '@lucide/vue'
import { message, request } from '../../lib/http'
import { projectPath, type Category, type Project } from './api'
import CategoryEditor from './CategoryEditor.vue'
import CategoryDeleteDialog from './CategoryDeleteDialog.vue'
import ReferenceEditor from '../ai/ReferenceEditor.vue'
const referenceCategory = ref<Category>()
const props = defineProps<{ project: Project }>()
const emit = defineEmits<{ changed: [] }>()
const items = ref<Category[]>([]),
  loading = ref(true),
  error = ref('')
const editing = ref<Category | null | undefined>(),
  deleting = ref<Category | null>(null)
async function load() {
  loading.value = true
  error.value = ''
  try {
    items.value = await request<Category[]>(`${projectPath(props.project.id)}/categories`)
  } catch (cause) {
    error.value = message(cause)
  } finally {
    loading.value = false
  }
}
function saved(item: Category) {
  const index = items.value.findIndex((current) => current.id === item.id)
  if (index < 0) items.value.push(item)
  else items.value[index] = item
  editing.value = undefined
  emit('changed')
}
function deleted(id: string) {
  items.value = items.value.filter((item) => item.id !== id)
  deleting.value = null
  emit('changed')
}
onMounted(load)
</script>
<template>
  <div class="panel-heading">
    <div>
      <h2>
        标注类别 <span class="count">{{ items.length }}</span>
      </h2>
      <p>使用英文或编号作为类别标识，中文填写在说明中。修改标识或说明不改变已有标注关联。</p>
    </div>
    <NButton
      v-if="!(project.archived || !managesProject(project))"
      type="primary"
      :disabled="loading || !!error"
      @click="editing = null"
      ><Plus :size="16" />添加类别</NButton
    >
  </div>
  <NAlert v-if="error" class="feedback" type="error" :show-icon="false" role="alert"
    >{{ error }} <NButton @click="load">重试</NButton></NAlert
  >
  <div v-if="loading" class="loading-state">正在加载类别…</div>
  <div v-else-if="!error && !items.length" class="empty-state">
    <Tags :size="34" />
    <h2>还没有类别</h2>
    <p>例如标识 seal_ring，中文说明“密封圈”；或标识 A01，中文说明“阀体”。</p>
    <NButton v-if="!(project.archived || !managesProject(project))" @click="editing = null"
      >添加第一个类别</NButton
    >
  </div>
  <div v-else-if="!error" class="table-wrap">
    <NTable :bordered="false" :single-line="true"
      ><thead>
        <tr>
          <th>类别标识</th>
          <th>中文说明</th>
          <th>显示颜色</th>
          <th class="align-right">操作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="item in items" :key="item.id">
          <td><span class="color-dot" :style="{ background: item.color }" />{{ item.name }}</td>
          <td>{{ item.description || '—' }}</td>
          <td class="muted">{{ item.color }}</td>
          <td>
            <div class="category-row-actions">
              <NButton
                v-if="platformAdmin"
                text
                type="primary"
                :disabled="project.archived || !managesProject(project)"
                @click="referenceCategory = item"
                >AI 参考资料</NButton
              >
              <NButton
                text
                type="primary"
                :disabled="project.archived || !managesProject(project)"
                :aria-label="`编辑类别 ${item.name}`"
                @click="editing = item"
                ><Pencil :size="14" />编辑</NButton
              ><NButton
                text
                type="error"
                :disabled="project.archived || !managesProject(project)"
                :aria-label="`删除类别 ${item.name}`"
                @click="deleting = item"
                ><Trash2 :size="14" />删除</NButton
              >
            </div>
          </td>
        </tr>
      </tbody></NTable
    >
  </div>
  <CategoryEditor
    v-if="editing !== undefined"
    :project-id="project.id"
    :category="editing"
    :categories="items"
    @close="editing = undefined"
    @saved="saved"
  />
  <ReferenceEditor
    v-if="referenceCategory"
    :project-id="project.id"
    :category="referenceCategory"
    @close="referenceCategory = undefined"
  />
  <CategoryDeleteDialog
    v-if="deleting"
    :project-id="project.id"
    :category="deleting"
    @close="deleting = null"
    @deleted="deleted"
  />
</template>
