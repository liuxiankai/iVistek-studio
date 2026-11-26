<script setup lang="ts">
import { onMounted, onUnmounted, ref } from 'vue'
import { NButton, NTag } from 'naive-ui'
import { request } from '../../lib/http'

interface PluginStatus {
  id: string
  available: boolean
  error: string
  name?: string
  version?: string
}
const items = ref<PluginStatus[]>([])
const busy = ref(false)
const error = ref('')
let disposed = false
let controller: AbortController | undefined

async function refresh() {
  if (busy.value || disposed) return
  busy.value = true
  controller = new AbortController()
  const timeout = setTimeout(() => controller?.abort(), 5000)
  try {
    const data = await request<unknown>('/detection/plugins/status', { signal: controller.signal })
    if (
      !Array.isArray(data) ||
      !data.every(
        (item): item is PluginStatus =>
          typeof item === 'object' &&
          item !== null &&
          typeof item.id === 'string' &&
          typeof item.available === 'boolean' &&
          typeof item.error === 'string' &&
          (!item.available || (typeof item.name === 'string' && typeof item.version === 'string')),
      ) ||
      new Set(data.map((item) => item.id)).size !== data.length
    ) {
      throw new Error('插件状态格式不匹配')
    }
    if (!disposed) {
      items.value = data
      error.value = ''
    }
  } catch {
    if (!disposed) {
      items.value = []
      error.value = '无法读取插件状态，请重试。'
    }
  } finally {
    clearTimeout(timeout)
    busy.value = false
  }
}
onMounted(() => void refresh())
onUnmounted(() => {
  disposed = true
  controller?.abort()
})
</script>

<template>
  <section aria-label="场景插件" class="plugin-status">
    <div class="section-heading">
      <h2>场景插件</h2>
      <NButton size="small" :loading="busy" :disabled="busy" @click="refresh">刷新插件</NButton>
    </div>
    <p class="caption">插件随服务端安装并在重启后加载。加载成功不代表模型或现场规则已通过验收。</p>
    <p v-if="error" role="status" class="caption">{{ error }}</p>
    <p v-else-if="!items.length" class="caption">
      {{ busy ? '正在读取插件状态…' : '尚未发现可用场景插件' }}
    </p>
    <div v-else class="service-list">
      <div v-for="item in items" :key="item.id" class="plugin-row">
        <div class="service-description">
          <h3>{{ item.name ?? item.id }}</h3>
          <p>{{ item.available ? `版本 ${item.version}` : item.error }}</p>
        </div>
        <NTag size="small" :bordered="false" :type="item.available ? 'success' : 'error'">{{
          item.available ? '已加载' : '不可用'
        }}</NTag>
      </div>
    </div>
  </section>
</template>

<style scoped>
.plugin-status {
  margin: 24px 0;
}
.plugin-status .service-list {
  grid-template-columns: repeat(2, minmax(0, 1fr));
}
.plugin-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 16px 20px;
  border: 1px solid var(--border);
  border-radius: var(--radius);
  background: var(--surface);
  box-shadow: var(--shadow-panel);
}
</style>
