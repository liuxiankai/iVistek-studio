<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { NAlert, NButton, NTable } from 'naive-ui'
import { HardDrive, RefreshCw, Trash2, Archive, ArrowRight, FolderOpen } from '@lucide/vue'
import AppDialog from '../../components/AppDialog.vue'
import { request, message } from '../../lib/http'
import TrainingStoragePanel from './TrainingStoragePanel.vue'

interface NodeUsage {
  role: string
  service_id: string
  state: string
  directory?: string
  total_bytes?: number
  disk_free_bytes?: number
  complete?: boolean
  measured_at?: string
  buckets?: { path: string; files: number; bytes: number }[]
}
interface Transfer {
  id: string
  name: string
  direction: string
  state: string
  bytes: number | null
  exists: boolean | null
  expired: boolean
  expires_at: string | null
}
interface Overview {
  nodes: NodeUsage[]
  measured_at: string
  reclaimable_bytes: number
  reclaimable_images: number
  reclaimable_complete: boolean
  projects: {
    id: string
    name: string
    archived: boolean
    images: number
    trashed: number
    original_bytes: number
    datasets: number
    models: number
    model_bytes: number
  }[]
  transfers: Transfer[]
  evidence: {
    event_count: number
    used_bytes: number
    retention_days: number
    max_storage_mb: number
  }
  purges: {
    image_id: string
    filename: string
    state: string
    released_bytes: number
    error: string
  }[]
}
const data = ref<Overview>(),
  busy = ref(false),
  error = ref(''),
  outcome = ref(''),
  cleanIds = ref<string[]>()
const route = useRoute(),
  router = useRouter()
const section = ref('overview')
const tabs = [
  { key: 'overview', label: '空间概览' },
  { key: 'training', label: '训练缓存' },
  { key: 'transfers', label: '导入导出' },
  { key: 'history', label: '清理记录' },
]
watch(
  () => route.query.section,
  (value) => {
    section.value = tabs.some((tab) => tab.key === value) ? String(value) : 'overview'
  },
  { immediate: true },
)
function switchSection(value: string) {
  void router.replace({ query: { ...route.query, section: value } })
}
const availableNodes = computed(
  () => data.value?.nodes.filter((n) => n.state === 'available') ?? [],
)
const totalBytes = computed(() =>
  availableNodes.value.reduce((sum, n) => sum + (n.total_bytes ?? 0), 0),
)
const expiredExports = computed(() => data.value?.transfers.filter((t) => t.expired) ?? [])
const expiredBytes = computed(() =>
  expiredExports.value.reduce((sum, t) => sum + (t.bytes ?? 0), 0),
)
const incomplete = computed(() =>
  data.value?.nodes.some((n) => n.state !== 'available' || !n.complete),
)
function groups(node: NodeUsage) {
  const grouped = new Map<string, { name: string; bytes: number; files: number }>()
  for (const bucket of node.buckets ?? []) {
    const name = label(bucket.path)
    const group = grouped.get(name) ?? { name, bytes: 0, files: 0 }
    group.bytes += bucket.bytes
    group.files += bucket.files
    grouped.set(name, group)
  }
  return [...grouped.values()].sort((a, b) => b.bytes - a.bytes)
}
const roles: Record<string, string> = {
  platform: '平台数据',
  trainer: '训练服务',
  inference: '推理服务',
  station: '工位端',
}
const states: Record<string, string> = {
  succeeded: '已完成',
  expired: '已过期',
  failed: '失败',
  cancelled: '已取消',
  queued: '排队中',
  running: '处理中',
  uploading: '上传中',
  completed: '已清理',
  pending: '待清理',
}
function bytes(value?: number | null) {
  if (value === undefined || value === null) return '未知'
  if (value < 1024) return `${value} B`
  if (value < 1024 ** 2) return `${(value / 1024).toFixed(2)} KiB`
  return value >= 1024 ** 3
    ? `${(value / 1024 ** 3).toFixed(2)} GiB`
    : `${(value / 1024 ** 2).toFixed(2)} MiB`
}
function label(path: string) {
  const labels: Record<string, string> = {
    'images/originals': '原始图片',
    'images/thumbnails': '缩略图',
    'images/staging': '导入暂存文件',
    'training/models': '平台模型权重',
    'training/exports': '模型导出文件',
    'training/packages': '训练数据包缓存',
    blobs: '训练端输入资源（数据包与权重）',
    '[root]': '数据库、配置及根目录文件',
    '[other]': '其他文件',
  }
  if (labels[path]) return labels[path]
  if (path.startsWith('project-transfers/')) return '项目导入导出包'
  if (path.startsWith('jobs/')) return '训练任务文件（解压图片、结果与日志）'
  if (path.startsWith('pretrained')) return '预训练模型缓存'
  if (path.startsWith('models')) return '模型文件'
  return '其他服务文件'
}
async function load() {
  busy.value = true
  error.value = ''
  try {
    data.value = await request<Overview>('/storage', { timeoutMs: 30000 })
  } catch (cause) {
    error.value = message(cause)
  } finally {
    busy.value = false
  }
}
async function cleanup() {
  if (busy.value || !cleanIds.value?.length) return
  busy.value = true
  error.value = ''
  try {
    const result = await request<{ results: { released_bytes: number; reason: string }[] }>(
      '/storage/clean-expired-exports',
      { method: 'POST', body: JSON.stringify({ transfer_ids: cleanIds.value }) },
    )
    outcome.value = `本次释放 ${bytes(result.results.reduce((sum, r) => sum + r.released_bytes, 0))}。${[...new Set(result.results.map((r) => r.reason))].join('；')}`
    cleanIds.value = undefined
    await load()
  } catch (cause) {
    error.value = message(cause)
  } finally {
    busy.value = false
  }
}
async function retry() {
  busy.value = true
  error.value = ''
  try {
    await request('/storage/retry-purges', { method: 'POST' })
    outcome.value = '已重试此前确认的文件清理，请查看清理记录。'
    await load()
  } catch (cause) {
    error.value = message(cause)
  } finally {
    busy.value = false
  }
}
onMounted(load)
</script>
<template>
  <div class="storage-workspace">
    <header class="page-header">
      <div>
        <h1><HardDrive :size="24" /> 存储管理</h1>
        <p>查看空间去向，清理不再需要的数据。</p>
      </div>
      <NButton :loading="busy" :disabled="busy" @click="load"
        ><RefreshCw :size="16" />刷新统计</NButton
      >
    </header>
    <NAlert v-if="error" type="error" :show-icon="false">{{ error }}</NAlert>
    <NAlert v-if="outcome" type="info" :show-icon="false">{{ outcome }}</NAlert>
    <div v-if="data" class="storage-metrics">
      <article class="metric">
        <span>服务文件占用</span
        ><strong>{{ availableNodes.length ? bytes(totalBytes) : '未知' }}</strong
        ><small>{{ incomplete ? '部分服务统计不完整' : '已连接服务的文件总量' }}</small>
      </article>
      <article class="metric">
        <span>回收站可释放</span><strong>{{ bytes(data.reclaimable_bytes) }}</strong
        ><small
          >{{ data.reclaimable_images }} 张图片{{
            data.reclaimable_complete ? '' : ' · 估算不完整'
          }}</small
        >
      </article>
      <article class="metric">
        <span>过期导出包</span><strong>{{ bytes(expiredBytes) }}</strong
        ><small>{{ expiredExports.length }} 个包可清理</small>
      </article>
    </div>
    <nav class="storage-tabs" aria-label="存储管理分类">
      <button
        v-for="tab in tabs"
        :key="tab.key"
        :class="{ active: section === tab.key }"
        :aria-current="section === tab.key ? 'page' : undefined"
        @click="switchSection(tab.key)"
      >
        {{ tab.label }}
      </button>
    </nav>
    <KeepAlive><TrainingStoragePanel v-if="section === 'training'" /></KeepAlive>
    <template v-if="data">
      <template v-if="section === 'overview'">
        <section class="storage-shortcuts" aria-label="空间清理入口">
          <button @click="switchSection('training')">
            <span class="shortcut-icon"><Archive :size="20" /></span
            ><span><strong>清理训练缓存</strong><small>按训练任务查看可释放空间</small></span
            ><ArrowRight :size="18" />
          </button>
          <a href="#storage-projects"
            ><span class="shortcut-icon"><Trash2 :size="20" /></span
            ><span
              ><strong>管理回收站</strong
              ><small>{{ data.reclaimable_images }} 张图片当前可永久删除</small></span
            ><ArrowRight :size="18"
          /></a>
        </section>
        <div class="section-heading">
          <h2>空间分布</h2>
          <span class="muted"
            >更新于 {{ new Date(data.measured_at).toLocaleTimeString('zh-CN') }}</span
          >
        </div>
        <div class="node-grid">
          <article v-for="node in data.nodes" :key="node.role" class="storage-card">
            <div class="section-heading">
              <h3>{{ roles[node.role] ?? node.role }}</h3>
              <span class="node-state" :class="{ unavailable: node.state !== 'available' }">{{
                node.state === 'available' ? (node.complete ? '已统计' : '部分统计') : '暂不可用'
              }}</span>
            </div>
            <template v-if="node.state === 'available'">
              <strong class="node-total">{{ bytes(node.total_bytes) }}</strong>
              <p class="muted">所在磁盘剩余 {{ bytes(node.disk_free_bytes) }}</p>
              <div class="usage-bar" aria-hidden="true">
                <span
                  v-for="(group, i) in groups(node)"
                  :key="group.name"
                  :style="{ flex: group.bytes || 0.001, opacity: 1 - Math.min(i, 5) * 0.12 }"
                />
              </div>
              <div v-for="group in groups(node).slice(0, 4)" :key="group.name" class="usage-row">
                <span>{{ group.name }}</span
                ><b>{{ bytes(group.bytes) }}</b>
              </div>
              <p v-if="!node.complete" class="muted">
                有目录未能完整统计，当前值仅包含已读取文件。
              </p>
              <details class="storage-details">
                <summary>查看目录明细</summary>
                <p class="directory-path">{{ node.directory }}</p>
                <div v-for="bucket in node.buckets" :key="bucket.path" class="directory-row">
                  <span
                    >{{ bucket.path }}<small>{{ bucket.files }} 个文件</small></span
                  ><b>{{ bytes(bucket.bytes) }}</b>
                </div>
              </details>
            </template>
            <p v-else class="node-empty">该服务暂不可访问或尚不支持存储统计，占用未知。</p>
          </article>
        </div>
        <section id="storage-projects" class="storage-card project-storage">
          <div class="section-heading">
            <div>
              <h2>项目与回收站</h2>
              <p class="muted">查看项目资源，进入回收站恢复或清理图片。</p>
            </div>
            <FolderOpen :size="21" />
          </div>
          <div v-if="data.projects.length" class="table-scroll">
            <NTable :bordered="false" :single-line="true"
              ><thead>
                <tr>
                  <th>项目</th>
                  <th>图片</th>
                  <th>原图登记大小</th>
                  <th>回收站</th>
                  <th>模型</th>
                  <th></th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="project in data.projects" :key="project.id">
                  <td>
                    <RouterLink :to="`/projects/${project.id}`">{{ project.name }}</RouterLink
                    ><small v-if="project.archived">已归档</small>
                  </td>
                  <td>
                    {{ project.images.toLocaleString()
                    }}<small>{{ project.datasets }} 个数据集</small>
                  </td>
                  <td>{{ bytes(project.original_bytes) }}</td>
                  <td>{{ project.trashed }} 张</td>
                  <td>{{ project.models }} 个 · {{ bytes(project.model_bytes) }}</td>
                  <td>
                    <RouterLink :to="`/projects/${project.id}/recycle-bin`"
                      >图片回收站 →</RouterLink
                    >
                  </td>
                </tr>
              </tbody></NTable
            >
          </div>
          <p v-else class="empty-storage">暂无项目数据</p>
        </section>
        <details class="storage-details accounting">
          <summary>统计范围与计算方式</summary>
          <p>
            占用按文件长度统计，并非磁盘分配块数；最多缓存 30
            秒。同一磁盘的剩余空间不要相加。项目登记大小包含回收站，不代表文件完整性检查。用户下载到其他目录的文件，以及未连接服务的目录不在统计范围。
          </p>
        </details>
      </template>
      <section v-if="section === 'transfers'" class="storage-card">
        <div class="section-heading">
          <div>
            <h2>项目导入导出包</h2>
            <p class="muted">最近 100 条任务 · 已完成导出包保留 24 小时，下载后重新计时</p>
          </div>
          <NButton
            type="primary"
            :disabled="busy || !expiredExports.length"
            @click="cleanIds = expiredExports.map((t) => t.id)"
            >清理列表中过期导出包</NButton
          >
        </div>
        <div v-if="data.transfers.length" class="table-scroll">
          <NTable :bordered="false" :single-line="true"
            ><thead>
              <tr>
                <th>项目</th>
                <th>方向</th>
                <th>状态</th>
                <th>文件大小</th>
                <th>保留至</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="transfer in data.transfers" :key="transfer.id">
                <td>{{ transfer.name }}</td>
                <td>{{ transfer.direction === 'export' ? '导出' : '导入' }}</td>
                <td>{{ states[transfer.state] ?? transfer.state }}</td>
                <td>
                  {{
                    transfer.exists === null
                      ? '未知'
                      : transfer.exists
                        ? bytes(transfer.bytes)
                        : '已清理 / 无文件'
                  }}
                </td>
                <td>
                  {{
                    transfer.expires_at
                      ? new Date(transfer.expires_at).toLocaleString('zh-CN')
                      : '—'
                  }}
                </td>
              </tr>
            </tbody></NTable
          >
        </div>
        <p v-else class="empty-storage">暂无导入导出记录</p>
      </section>
      <section v-if="section === 'history'" class="storage-card">
        <div class="section-heading">
          <div>
            <h2>图片清理记录</h2>
            <p class="muted">最近 50 条永久删除记录</p>
          </div>
          <NButton
            :disabled="busy || !data.purges.some((p) => p.state !== 'completed')"
            @click="retry"
            >重试未完成的文件清理</NButton
          >
        </div>
        <div v-if="data.purges.length" class="table-scroll">
          <NTable :bordered="false" :single-line="true"
            ><thead>
              <tr>
                <th>图片</th>
                <th>状态</th>
                <th>累计确认释放</th>
                <th>说明</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="purge in data.purges" :key="purge.image_id">
                <td>{{ purge.filename }}</td>
                <td>{{ states[purge.state] ?? purge.state }}</td>
                <td>{{ bytes(purge.released_bytes) }}</td>
                <td>{{ purge.error || '—' }}</td>
              </tr>
            </tbody></NTable
          >
        </div>
        <p v-else class="empty-storage">还没有永久删除记录</p>
        <details class="storage-details">
          <summary>清理记录与保留规则</summary>
          <p>
            异常退出时释放量可能少计，重试不会重复计算已删除文件。训练缓存清理结果显示在操作完成提示中，本列表仅包含图片清理。
          </p>
          <p>
            检测证据 {{ data.evidence.event_count }} 条，逻辑内容
            {{ bytes(data.evidence.used_bytes) }}，保留 {{ data.evidence.retention_days }} 天、上限
            {{ data.evidence.max_storage_mb }}
            MiB。已计入数据库文件，不另行相加。图片回收站不自动永久清空。
          </p>
        </details>
      </section>
    </template>
    <div v-else-if="busy" class="empty-storage">正在统计存储空间…</div>
    <AppDialog v-if="cleanIds" title="清理过期导出包" :busy="busy" @close="cleanIds = undefined"
      ><div class="dialog-body">
        <p>清理 {{ cleanIds.length }} 个过期导出包。原项目数据保留，之后可重新导出。</p>
        <p class="muted">刚被下载或尚未过期的包会跳过。</p>
        <NAlert v-if="error" type="error">{{ error }}</NAlert>
      </div>
      <div class="dialog-footer">
        <NButton :disabled="busy" @click="cleanIds = undefined">取消</NButton
        ><NButton type="primary" :disabled="busy" :loading="busy" @click="cleanup"
          >确认清理</NButton
        >
      </div></AppDialog
    >
  </div>
</template>
<style scoped>
.storage-workspace {
  max-width: 1500px;
  margin: 0 auto;
}
h1 {
  display: flex;
  align-items: center;
  gap: 10px;
}
h2,
h3,
p {
  margin-top: 0;
}
h3 {
  font-size: 15px;
}
.storage-metrics {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 16px;
  margin: 24px 0;
}
.metric {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 16px;
  padding: 22px 24px;
  display: grid;
  gap: 8px;
}
.metric > span,
.metric small {
  color: var(--text-secondary);
}
.metric strong {
  font-size: 30px;
  line-height: 1.3;
  letter-spacing: -1px;
  font-variant-numeric: tabular-nums;
}
.storage-tabs {
  display: flex;
  gap: 24px;
  border-bottom: 1px solid var(--border);
  margin: 24px 0;
  overflow-x: auto;
}
.storage-tabs button {
  background: none;
  border: 0;
  border-bottom: 3px solid transparent;
  padding: 12px 2px;
  cursor: pointer;
  color: var(--text-secondary);
  white-space: nowrap;
  font: inherit;
}
.storage-tabs button.active {
  color: var(--accent);
  border-bottom-color: var(--accent);
  font-weight: 600;
}
.storage-shortcuts {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 16px;
  margin-bottom: 28px;
}
.storage-shortcuts > * {
  padding: 18px;
  border: 1px solid var(--border);
  border-radius: 12px;
  background: var(--surface);
  color: var(--text);
  display: flex;
  gap: 14px;
  align-items: center;
  cursor: pointer;
  text-align: left;
  text-decoration: none;
  font: inherit;
}
.storage-shortcuts > *:hover {
  border-color: var(--accent);
}
.shortcut-icon {
  background: var(--accent-soft);
  color: var(--accent);
  padding: 10px;
  display: flex;
  border-radius: 10px;
}
.storage-shortcuts > * > span:nth-child(2) {
  flex: 1;
}
.storage-shortcuts small,
td small {
  display: block;
  color: var(--text-secondary);
  margin-top: 4px;
}
.section-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 18px;
  flex-wrap: wrap;
}
.section-heading h2,
.section-heading h3 {
  margin-bottom: 0;
}
.section-heading p {
  margin: 6px 0 0;
}
.node-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(270px, 1fr));
  gap: 16px;
  margin-bottom: 24px;
  align-items: start;
}
.storage-card {
  padding: 24px;
  border: 1px solid var(--border);
  border-radius: 16px;
  background: var(--surface);
  min-width: 0;
}
.node-total {
  font-size: 26px;
  font-variant-numeric: tabular-nums;
  display: block;
  margin: 10px 0 6px;
}
.node-state {
  padding: 3px 8px;
  border-radius: 6px;
  background: var(--accent-soft);
  color: var(--accent);
  font-size: 12px;
}
.node-state.unavailable {
  background: var(--surface-soft);
  color: var(--text-secondary);
}
.usage-bar {
  display: flex;
  gap: 3px;
  height: 8px;
  border-radius: 5px;
  overflow: hidden;
  margin: 20px 0;
  background: var(--surface-soft);
}
.usage-bar span {
  background: var(--accent);
}
.usage-row {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  margin: 12px 0;
  font-size: 13px;
}
.usage-row b,
.directory-row b {
  white-space: nowrap;
  font-weight: 500;
  font-variant-numeric: tabular-nums;
}
.storage-details {
  border-top: 1px solid var(--border);
  margin-top: 20px;
  padding-top: 14px;
  color: var(--text-secondary);
  font-size: 13px;
}
.storage-details summary {
  cursor: pointer;
}
.storage-details p {
  margin-top: 12px;
  line-height: 1.8;
}
.directory-path,
.directory-row {
  overflow-wrap: anywhere;
}
.directory-row {
  display: flex;
  justify-content: space-between;
  gap: 14px;
  padding: 10px 0;
}
.directory-row small {
  display: block;
}
.node-empty,
.empty-storage {
  padding: 32px 4px;
  text-align: center;
  color: var(--text-secondary);
}
.table-scroll {
  overflow-x: auto;
}
.table-scroll table {
  min-width: 650px;
}
.accounting {
  border: 0;
  margin: 14px 0;
}
@media (max-width: 800px) {
  .storage-metrics {
    gap: 8px;
  }
  .metric {
    padding: 16px;
  }
  .metric strong {
    font-size: 23px;
  }
  .storage-shortcuts {
    grid-template-columns: 1fr;
  }
}
@media (max-width: 560px) {
  .storage-metrics {
    grid-template-columns: 1fr;
  }
}
</style>
