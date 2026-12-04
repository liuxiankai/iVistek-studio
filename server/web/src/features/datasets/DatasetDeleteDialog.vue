<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { NAlert, NButton } from 'naive-ui'
import AppDialog from '../../components/AppDialog.vue'
import PagePagination from '../../components/PagePagination.vue'
import ReferenceList, { type DataReference } from '../projects/ReferenceList.vue'
import { HttpError, message, request } from '../../lib/http'

const props = defineProps<{ projectId: string; versionId: string; name: string }>()
const emit = defineEmits<{
  close: []
  deleted: [
    result: {
      name: string
      reclaimable_images: number
      reclaimable_bytes: number
      reclaimable_complete: boolean
      recycle_href: string
    },
  ]
}>()
interface ReferencePage {
  items: DataReference[]
  total: number
  page: number
  page_size: number
}
interface Impact {
  can_delete: boolean
  fingerprint: string
  image_count: number
  trashed_count: number
  retained_trashed_count: number
  reclaimable_images: number
  reclaimable_bytes: number
  reclaimable_complete: boolean
  importing: boolean
  archived: boolean
  references: ReferencePage
}
const data = ref<Impact>(),
  busy = ref(false),
  deleting = ref(false),
  error = ref('')
const stale = ref(false)
const base = `/projects/${props.projectId}/datasets/${props.versionId}`
function bytes(value: number) {
  if (value < 1024) return `${value} B`
  if (value < 1024 ** 2) return `${(value / 1024).toFixed(2)} KiB`
  return value < 1024 ** 3
    ? `${(value / 1024 ** 2).toFixed(2)} MiB`
    : `${(value / 1024 ** 3).toFixed(2)} GiB`
}
async function load() {
  busy.value = true
  error.value = ''
  data.value = undefined
  stale.value = false
  try {
    data.value = await request<Impact>(`${base}/deletion-preview`)
  } catch (cause) {
    error.value = message(cause)
  } finally {
    busy.value = false
  }
}
async function references(page: number) {
  if (!data.value) return
  busy.value = true
  error.value = ''
  try {
    data.value.references = await request<ReferencePage>(`${base}/references?page=${page}`)
  } catch (cause) {
    error.value = message(cause)
  } finally {
    busy.value = false
  }
}
async function remove() {
  if (!data.value?.can_delete || busy.value || stale.value) return
  busy.value = true
  deleting.value = true
  error.value = ''
  try {
    const result = await request<{
      name: string
      reclaimable_images: number
      reclaimable_bytes: number
      reclaimable_complete: boolean
      recycle_href: string
    }>(`${base}/delete`, {
      method: 'POST',
      body: JSON.stringify({ fingerprint: data.value.fingerprint }),
    })
    emit('deleted', result)
  } catch (cause) {
    error.value = message(cause)
    if (cause instanceof HttpError && [404, 409].includes(cause.status)) stale.value = true
  } finally {
    busy.value = false
    deleting.value = false
  }
}
onMounted(load)
</script>
<template>
  <AppDialog title="数据集引用与删除影响" :busy="busy" @close="emit('close')">
    <div class="dialog-body">
      <p>检查版本「{{ name }}」。删除后版本快照不可恢复，工作区图片和当前标注保留。</p>
      <p v-if="busy && !data">正在检查引用与回收影响…</p>
      <NAlert v-if="error" type="error" :show-icon="false">{{ error }}</NAlert>
      <template v-if="data">
        <p v-if="data.archived">归档项目只读，不能删除版本。</p>
        <NAlert v-if="data.references.total" type="warning" :show-icon="false"
          >有
          {{ data.references.total }}
          项引用或占用，当前不能删除。已结束的训练和验证仍需保留版本以便追溯；不再需要的后续版本可先单独查看删除影响。</NAlert
        >
        <p v-else>当前没有训练、模型、验证、后续版本或打包任务阻止删除。</p>
        <ReferenceList :items="data.references.items" @navigate="emit('close')" />
        <PagePagination
          v-if="data.references.total > data.references.page_size"
          :page="data.references.page"
          :page-size="data.references.page_size"
          :total="data.references.total"
          :busy="busy"
          @change="references"
        />
        <p>涉及 {{ data.image_count }} 张图片，其中 {{ data.trashed_count }} 张已在回收站。</p>
        <p>
          若删除获准，解除引用后预计有 {{ data.reclaimable_images }} 张回收站图片可永久删除，可回收
          {{ bytes(data.reclaimable_bytes)
          }}{{ data.reclaimable_complete ? '' : '（统计不完整，仅为已读取部分）' }}。另有
          {{ data.retained_trashed_count }} 张仍需保留或等待任务结束。
        </p>
        <p v-if="data.importing">项目存在导入任务，暂不计入可回收图片；结束后请刷新回收站。</p>
        <p>
          <strong>本次删除不释放原图空间。</strong
          >之后需进入回收站另行确认永久删除；数据库文件也不一定立即缩小。
        </p>
      </template>
    </div>
    <footer class="dialog-footer">
      <NButton :disabled="busy" @click="emit('close')">关闭</NButton>
      <NButton :disabled="busy" @click="load">重新检查影响</NButton>
      <NButton
        type="error"
        :disabled="busy || stale || !data?.can_delete"
        :loading="deleting"
        @click="remove"
        >确认删除版本</NButton
      >
    </footer>
  </AppDialog>
</template>
