<script setup lang="ts">
import { ref, watch } from 'vue'
import { NAlert, NButton } from 'naive-ui'
import { request, message } from '../../lib/http'
import PagePagination from '../../components/PagePagination.vue'
import ReferenceList, { type DataReference } from './ReferenceList.vue'

const props = defineProps<{
  projectId: string
  imageId: string
  showLocation?: boolean
  compact?: boolean
}>()
const emit = defineEmits<{ navigate: [] }>()
interface References {
  items: DataReference[]
  total: number
  page: number
  page_size: number
  can_purge: boolean
  importing: boolean
  archived: boolean
  image: { deleted_at: string | null; filename?: string }
}
const data = ref<References>(),
  busy = ref(false),
  error = ref('')
let generation = 0
async function load(page = 1) {
  const current = ++generation
  busy.value = true
  error.value = ''
  data.value = undefined
  try {
    const result = await request<References>(
      `/projects/${props.projectId}/images/${props.imageId}/references?page=${page}`,
    )
    if (!result.image || !Array.isArray(result.items) || typeof result.total !== 'number') {
      throw new Error('引用信息格式不完整，请刷新后重试')
    }
    if (current === generation) data.value = result
  } catch (cause) {
    if (current === generation) error.value = message(cause)
  } finally {
    if (current === generation) busy.value = false
  }
}
watch(
  () => [props.projectId, props.imageId],
  () => load(),
  { immediate: true },
)
</script>
<template>
  <section aria-label="图片引用关系">
    <h3>{{ compact ? '引用记录' : '引用关系与保留原因' }}</h3>
    <p v-if="busy">正在检查引用…</p>
    <NAlert v-if="error" type="error" :show-icon="false"
      >引用暂不可读取：{{ error }}<NButton @click="load()">重试引用检查</NButton></NAlert
    >
    <template v-if="data">
      <div v-if="showLocation" class="image-location">
        <p>此处展示版本冻结的标注，原图与项目共用。</p>
        <RouterLink
          v-if="!data.image.deleted_at"
          :to="`/projects/${projectId}/annotate?image=${imageId}`"
          @click="emit('navigate')"
          >查看当前图片与标注</RouterLink
        >
        <RouterLink
          v-else
          :to="{
            path: `/projects/${projectId}/recycle-bin`,
            query: { search: data.image.filename },
          }"
          @click="emit('navigate')"
          >在回收站查找此图片</RouterLink
        >
      </div>
      <p v-if="compact">{{ data.total ? `共 ${data.total} 项引用` : '暂无引用记录' }}</p>
      <template v-else>
        <p v-if="data.total">
          共 {{ data.total }} 项引用。训练、模型和验证记录可能通过数据集版本间接使用此图片。
        </p>
        <p v-else>
          无历史引用。{{
            data.image.deleted_at ? '当前图片位于回收站。' : '如不再需要，可先移入回收站。'
          }}
        </p>
        <p v-if="data.archived">归档项目只读，不能永久删除图片。</p>
        <p v-else-if="data.importing">项目仍有导入任务，暂不能永久删除图片。</p>
        <p v-else-if="data.can_purge">当前可在回收站选择永久删除；执行时会再次核对引用。</p>
      </template>
      <ReferenceList :items="data.items" @navigate="emit('navigate')" />
      <div v-if="compact && data.total > data.page_size" class="reference-pages">
        <NButton size="small" :disabled="busy || data.page === 1" @click="load(data.page - 1)"
          >上一页</NButton
        >
        <span>{{ data.page }} / {{ Math.ceil(data.total / data.page_size) }}</span>
        <NButton
          size="small"
          :disabled="busy || data.page * data.page_size >= data.total"
          @click="load(data.page + 1)"
          >下一页</NButton
        >
      </div>
      <PagePagination
        v-else-if="data.total > data.page_size"
        :page="data.page"
        :page-size="data.page_size"
        :total="data.total"
        :busy="busy"
        @change="load"
      />
    </template>
  </section>
</template>
<style scoped>
.reference-pages {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
</style>
