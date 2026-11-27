<script setup lang="ts">
import { ref, watch, onUnmounted } from 'vue'
import { NAlert, NButton } from 'naive-ui'
import AppDialog from '../../components/AppDialog.vue'
import PagePagination from '../../components/PagePagination.vue'
import { request, message } from '../../lib/http'
import { dateLabel, type Page } from '../projects/api'
import type { ConfigurationVersion } from './api'
const props = defineProps<{ stationId: string }>()
const emit = defineEmits<{ close: [] }>()
const page = ref(1),
  pageSize = ref(20),
  total = ref(0),
  items = ref<ConfigurationVersion[]>([]),
  error = ref(''),
  busy = ref(false)
let controller: AbortController | undefined
async function load() {
  controller?.abort()
  const current = new AbortController()
  controller = current
  busy.value = true
  error.value = ''
  try {
    const result = await request<Page<ConfigurationVersion>>(
      `/stations/${encodeURIComponent(props.stationId)}/configuration/history?page=${page.value}&page_size=${pageSize.value}`,
      { signal: current.signal },
    )
    if (!current.signal.aborted) {
      items.value = result.items
      total.value = result.total
    }
  } catch (cause) {
    if (!current.signal.aborted) error.value = message(cause)
  } finally {
    if (!current.signal.aborted) busy.value = false
  }
}
watch([page, pageSize], () => void load(), { immediate: true })
onUnmounted(() => controller?.abort())
</script>
<template>
  <AppDialog title="配置历史" wide @close="emit('close')">
    <div class="dialog-body">
      <NAlert v-if="error" type="error">{{ error }}<NButton @click="load">重试</NButton></NAlert>
      <p v-else-if="!items.length">{{ busy ? '正在加载…' : '尚未保存工位配置。' }}</p>
      <div class="history-list">
        <article v-for="item in items" :key="item.revision">
          <header>
            <strong>版本 {{ item.revision }} · {{ item.name }}</strong
            ><span>{{ dateLabel(item.created_at) }}</span>
          </header>
          <p>{{ item.enabled ? '工位启用' : '工位停用' }} · {{ item.sources.length }} 个视频源</p>
          <ul>
            <li v-for="source in item.sources" :key="source.id">
              {{ source.name }} ·
              {{
                source.kind === 'image' ? '图片文件' : source.kind === 'file' ? '视频文件' : 'RTSP'
              }}
              · {{ source.enabled ? '启用' : '停用' }}<small>{{ source.address }}</small>
            </li>
          </ul>
        </article>
      </div>
      <PagePagination
        v-if="total"
        :page="page"
        :page-size="pageSize"
        :total="total"
        :busy="busy"
        @change="page = $event"
        @size-change="
          ($event) => {
            pageSize = $event
            page = 1
          }
        "
      />
    </div>
  </AppDialog>
</template>
<style scoped>
.history-list {
  max-height: 60vh;
  overflow: auto;
}
article {
  border-bottom: 1px solid var(--border);
  padding: 12px 0;
}
header {
  display: flex;
  justify-content: space-between;
}
header span,
p,
small {
  color: var(--muted);
  font-size: 12px;
}
small {
  display: block;
  overflow-wrap: anywhere;
}
li {
  margin: 8px 0;
}
</style>
