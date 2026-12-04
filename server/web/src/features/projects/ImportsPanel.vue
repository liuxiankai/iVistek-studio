<script setup lang="ts">
import { runsModels } from '../accounts/session'
import {
  NButton,
  NButtonGroup,
  NAlert,
  NInput,
  NTable,
  NTag,
  NUpload,
  NUploadDragger,
  useMessage,
  type UploadFileInfo,
} from 'naive-ui'
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { UploadCloud, RefreshCw, FileImage, Film, X } from '@lucide/vue'
import VideoImportPanel from './VideoImportPanel.vue'
import AppDialog from '../../components/AppDialog.vue'
import PagePagination from '../../components/PagePagination.vue'
import { message, request } from '../../lib/http'
import { uploadFile } from '../../lib/upload'
import ImportProgress from './ImportProgress.vue'
import { activeImport, batchProgress, byteLabel } from './importProgress'
import { projectPath, type ImportBatch, type ImportIssue, type Project } from './api'

const props = defineProps<{ project: Project }>()
const emit = defineEmits<{ changed: [] }>()
const notices = useMessage()
const mode = ref<'images' | 'video'>('images')
const videoBusy = ref(false),
  activeVideoId = ref('')
const batches = ref<ImportBatch[]>([]),
  selected = ref<File[]>([]),
  name = ref(''),
  error = ref(''),
  loadError = ref(''),
  uploadErrors = ref<string[]>([])
const uploading = ref(false),
  loaded = ref(false),
  sent = ref(0),
  handling = ref('')
const issueBatch = ref<ImportBatch | null>(null),
  issues = ref<ImportIssue[]>([]),
  issueTotal = ref(0),
  issuePage = ref(1),
  issuePageSize = ref(50),
  issueLoading = ref(false),
  issueError = ref('')
const activeUpload = ref<ImportBatch | null>(null)
const phase = ref<'preparing' | 'uploading' | 'submitting'>('preparing')
const currentFile = ref<File | null>(null),
  filePercentage = ref(0),
  transferred = ref(0)
const selectedSize = computed(() => selected.value.reduce((sum, file) => sum + file.size, 0))
const activeCount = computed(() => batches.value.filter(activeImport).length)
const issuesOnly = ref(false)
const hasIssues = (batch: ImportBatch) =>
  batch.failed > 0 || batch.duplicate > 0 || batch.state === 'failed'
const issueCount = computed(() => batches.value.filter(hasIssues).length)
const displayBatches = computed(() =>
  batches.value
    .filter((batch) => !issuesOnly.value || hasIssues(batch))
    .sort((a, b) => Number(activeImport(b)) - Number(activeImport(a))),
)
const labels = {
  uploading: '待完成上传',
  queued: '等待处理',
  running: '正在处理',
  completed: '处理完成',
  cancelled: '已取消',
  failed: '处理失败',
}
const fileList = ref<UploadFileInfo[]>([])
let disposed = false
let timer: ReturnType<typeof setTimeout> | undefined
let uploadController: AbortController | undefined
let issueController: AbortController | undefined
let polling = false
const base = () => `${projectPath(props.project.id)}/imports`
const importTime = (value: string) =>
  new Date(value).toLocaleString('zh-CN', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  })
function choose(files: UploadFileInfo[]) {
  if (uploading.value) return
  if (files.length > 5000) {
    error.value = '每个批次最多选择 5000 张图片。'
    return
  }
  fileList.value = files
  selected.value = files.flatMap((item) => (item.file ? [item.file] : []))
  error.value = ''
  uploadErrors.value = []
  if (!name.value) name.value = `图片导入 ${new Date().toLocaleString('zh-CN', { hour12: false })}`
}
function openFilePicker(event: KeyboardEvent) {
  ;(event.currentTarget as HTMLElement).click()
}
async function refresh() {
  if (disposed || polling) return
  polling = true
  clearTimeout(timer)
  try {
    const result = await request<ImportBatch[]>(base())
    if (disposed) return
    if (JSON.stringify(batches.value) !== JSON.stringify(result)) emit('changed')
    batches.value = result
    loaded.value = true
    loadError.value = ''
  } catch (cause) {
    if (!disposed) loadError.value = message(cause)
  } finally {
    polling = false
    if (!disposed) {
      const active =
        uploading.value ||
        videoBusy.value ||
        batches.value.some((batch) => ['uploading', 'queued', 'running'].includes(batch.state))
      timer = setTimeout(() => void refresh(), active || loadError.value ? 1500 : 15000)
    }
  }
}
async function start() {
  if (!selected.value.length || uploading.value) return
  uploading.value = true
  error.value = ''
  uploadErrors.value = []
  sent.value = 0
  phase.value = 'preparing'
  currentFile.value = null
  filePercentage.value = 0
  transferred.value = 0
  uploadController = new AbortController()
  try {
    const batch = await request<ImportBatch>(base(), {
      method: 'POST',
      body: JSON.stringify({ name: name.value.trim() }),
    })
    activeUpload.value = batch
    let accepted = 0
    for (const file of selected.value) {
      if (uploadController.signal.aborted || disposed) break
      phase.value = 'uploading'
      currentFile.value = file
      filePercentage.value = 0
      transferred.value = 0
      try {
        if (file.size > 25 * 1024 * 1024) throw new Error('超过 25 MB 限制')
        await uploadFile(
          `${base()}/${batch.id}/files/${crypto.randomUUID()}?filename=${encodeURIComponent(file.name)}`,
          file,
          uploadController.signal,
          (value, loaded) => {
            filePercentage.value = value
            transferred.value = Math.min(loaded, file.size)
          },
          120000,
        )
        accepted++
      } catch (cause) {
        if (uploadController.signal.aborted || disposed) break
        uploadErrors.value.push(`${file.name}：${message(cause)}`)
      }
      sent.value++
      filePercentage.value = 0
    }
    if (disposed) return
    phase.value = 'submitting'
    if (uploadController.signal.aborted || !accepted)
      await request(`${base()}/${batch.id}/cancel`, { method: 'POST' })
    else await request(`${base()}/${batch.id}/submit`, { method: 'POST' })
    selected.value = []
    name.value = ''
    fileList.value = []
    notices.success(
      uploadController.signal.aborted || !accepted ? '上传已停止' : '上传完成，正在后台处理',
    )
    await refresh()
  } catch (cause) {
    if (!disposed)
      error.value = `${message(cause)} 已接收的文件保存在导入记录中，可在那里继续处理或取消。`
  } finally {
    uploading.value = false
    activeUpload.value = null
  }
}
async function action(batch: ImportBatch, command: 'submit' | 'cancel') {
  handling.value = batch.id
  error.value = ''
  try {
    await request(`${base()}/${batch.id}/${command}`, { method: 'POST' })
    await refresh()
  } catch (cause) {
    error.value = message(cause)
  } finally {
    handling.value = ''
  }
}
async function showIssues(batch: ImportBatch, page = 1) {
  issueController?.abort()
  const current = new AbortController()
  issueController = current
  issueLoading.value = true
  issueBatch.value = batch
  issuePage.value = page
  issueError.value = ''
  issues.value = []
  try {
    const result = await request<{ items: ImportIssue[]; total: number }>(
      `${base()}/${batch.id}/issues?page=${page}&page_size=${issuePageSize.value}`,
      { signal: current.signal },
    )
    if (!current.signal.aborted && issueBatch.value?.id === batch.id) {
      issues.value = result.items
      issueTotal.value = result.total
    }
  } catch (cause) {
    if (!current.signal.aborted) issueError.value = message(cause)
  } finally {
    if (!current.signal.aborted) issueLoading.value = false
  }
}
onMounted(refresh)
onUnmounted(() => {
  disposed = true
  clearTimeout(timer)
  uploadController?.abort()
  issueController?.abort()
})
</script>
<template>
  <div class="import-workspace">
    <div class="panel-heading">
      <div>
        <h2>导入记录</h2>
      </div>
      <NButton @click="refresh"><RefreshCw :size="15" />刷新记录</NButton>
    </div>
    <NAlert v-if="error" class="feedback" type="error" :show-icon="false" role="alert">{{
      error
    }}</NAlert>
    <NAlert v-if="loadError" class="feedback" type="error" :show-icon="false" role="alert">
      {{ loadError }} <NButton @click="refresh">重试</NButton>
    </NAlert>
    <div
      class="import-content"
      :class="{ 'is-archived': project.archived || !runsModels(project) }"
    >
      <section
        v-if="!(project.archived || !runsModels(project))"
        class="import-composer"
        aria-label="导入数据"
      >
        <div class="import-method">
          <div class="import-method-heading">
            <h3>添加素材</h3>
          </div>
          <NButtonGroup aria-label="导入方式">
            <NButton
              :type="mode === 'images' ? 'primary' : 'default'"
              :secondary="mode === 'images'"
              :aria-pressed="mode === 'images'"
              :disabled="uploading || videoBusy"
              @click="mode = 'images'"
              ><FileImage :size="15" />图片导入</NButton
            >
            <NButton
              :type="mode === 'video' ? 'primary' : 'default'"
              :secondary="mode === 'video'"
              :aria-pressed="mode === 'video'"
              :disabled="uploading || videoBusy"
              @click="mode = 'video'"
              ><Film :size="15" />视频抽帧</NButton
            >
          </NButtonGroup>
        </div>
        <VideoImportPanel
          v-if="!(project.archived || !runsModels(project)) && mode === 'video'"
          :project-id="project.id"
          @changed="refresh"
          @busy="videoBusy = $event"
          @active-batch="activeVideoId = $event"
        />
        <section
          v-if="!(project.archived || !runsModels(project)) && mode === 'images'"
          class="import-box"
        >
          <ImportProgress
            v-if="uploading"
            :steps="['上传图片', '图片入库']"
            :step="0"
            :title="
              phase === 'preparing'
                ? '正在创建导入任务'
                : phase === 'submitting'
                  ? '正在确认上传结果'
                  : '正在上传图片'
            "
            :percentage="
              phase === 'uploading'
                ? Math.floor(((sent + filePercentage / 100) / Math.max(selected.length, 1)) * 100)
                : null
            "
            :detail="
              phase === 'uploading'
                ? `已处理 ${sent} / ${selected.length} 张 · 上传失败 ${uploadErrors.length} 张 · 当前文件 ${currentFile?.name}（${byteLabel(transferred)} / ${byteLabel(currentFile?.size ?? 0)}），请保持当前页面打开`
                : '请保持当前页面打开，提交后可在下方查看后台处理进度。'
            "
          />
          <NUpload
            :file-list="fileList"
            :default-upload="false"
            :show-file-list="false"
            multiple
            accept="image/jpeg,image/png,image/bmp,image/webp"
            :input-props="{ 'aria-label': '选择导入图片' }"
            :disabled="uploading"
            @update:file-list="choose"
          >
            <NUploadDragger
              class="upload-target image-upload-target"
              role="button"
              :tabindex="uploading ? -1 : 0"
              :aria-disabled="uploading"
              aria-label="选择或拖放图片"
              @keydown.enter.prevent="openFilePicker"
              @keydown.space.prevent="openFilePicker"
            >
              <UploadCloud :size="32" :stroke-width="1.4" /><strong>{{
                selected.length
                  ? `已选择 ${selected.length.toLocaleString()} 张图片`
                  : '拖放图片到这里，或点击选择'
              }}</strong
              ><span>JPEG / PNG / BMP / WebP · 单张不超过 25 MB · 每批最多 5000 张</span>
            </NUploadDragger>
          </NUpload>
          <form v-if="selected.length" class="import-controls" @submit.prevent="start">
            <div class="field-stack batch-name">
              <label for="batch-name">批次名称</label
              ><NInput
                v-model:value="name"
                :input-props="{ id: 'batch-name', 'aria-label': '批次名称' }"
                :maxlength="100"
                :disabled="uploading"
              />
            </div>
            <span class="import-selection-size">共 {{ byteLabel(selectedSize) }}</span>
            <NButton v-if="!uploading" attr-type="submit" type="primary" :disabled="!name.trim()">
              <UploadCloud :size="16" />开始导入</NButton
            ><NButton v-else attr-type="button" @click="uploadController?.abort()">
              <X :size="16" />停止上传
            </NButton>
          </form>
          <div v-if="uploadErrors.length" class="upload-errors">
            <strong>{{ uploadErrors.length }} 个文件上传失败，可重新选择后导入</strong>
            <ul>
              <li v-for="(item, index) in uploadErrors.slice(0, 20)" :key="index">{{ item }}</li>
            </ul>
            <p v-if="uploadErrors.length > 20">仅显示前 20 条上传错误。</p>
          </div>
        </section>
      </section>
      <section class="import-records" aria-label="导入批次记录">
        <div class="panel-heading subheading">
          <div>
            <h3>
              批次记录 <span class="batch-count">{{ batches.length }}</span>
            </h3>
            <p>最近 50 个批次，进行中的任务排在前面。</p>
          </div>
          <NTag v-if="activeCount" type="info" :bordered="false"
            >{{ activeCount }} 个任务进行中</NTag
          >
          <NButton
            v-if="batches.length"
            size="small"
            :aria-pressed="issuesOnly"
            :type="issuesOnly ? 'primary' : 'default'"
            @click="issuesOnly = !issuesOnly"
            >只看重复或失败（{{ issueCount }}）</NButton
          >
        </div>
        <div v-if="!loaded && !loadError" class="loading-state">正在读取记录…</div>
        <div v-else-if="!batches.length" class="empty-state small">
          <FileImage :size="32" />
          <h2>暂无导入记录</h2>
          <p>导入的图片会按批次保留来源与处理结果。</p>
        </div>
        <p v-else-if="!displayBatches.length" class="muted">最近批次中没有重复或失败记录。</p>
        <div v-else class="batch-list" aria-label="导入批次">
          <div class="batch-columns" aria-hidden="true">
            <span>批次 / 来源</span><span>状态</span><span>处理结果（张）</span><span>操作</span>
          </div>
          <section
            v-for="batch in displayBatches"
            :key="batch.id"
            class="batch-card"
            :class="{ 'batch-card-active': activeImport(batch) }"
          >
            <div class="batch-summary">
              <div class="batch-title">
                <span class="batch-source-icon" :class="{ video: batch.video }"
                  ><Film v-if="batch.video" :size="18" /><FileImage v-else :size="18"
                /></span>
                <div class="batch-identity">
                  <h3 :title="batch.name">{{ batch.name }}</h3>
                  <small
                    >{{ importTime(batch.created_at) }} ·
                    {{ batch.video ? '视频抽帧' : '图片导入' }} ·
                    {{ batch.video?.status === 'pending' ? '已抽取' : '共' }}
                    {{ batch.total }} 张</small
                  >
                  <p v-if="batch.video" class="video-batch-detail" :title="batch.video.filename">
                    <span class="batch-source-name">{{
                      batch.video.filename || '视频待上传'
                    }}</span>
                    <span
                      >每 {{ batch.video.interval_seconds }} 秒一张 ·
                      {{ batch.video.start_seconds }} 秒至
                      {{
                        batch.video.end_seconds === null
                          ? '视频结尾'
                          : `${batch.video.end_seconds} 秒`
                      }}</span
                    >
                  </p>
                </div>
              </div>
              <div class="batch-status">
                <NTag
                  size="small"
                  :bordered="false"
                  :type="
                    batch.state === 'failed'
                      ? 'error'
                      : batch.state === 'completed'
                        ? batch.failed
                          ? 'warning'
                          : 'success'
                        : activeImport(batch)
                          ? 'info'
                          : 'default'
                  "
                  >{{
                    batch.video && batch.state === 'running'
                      ? batch.video.status === 'pending'
                        ? '正在抽帧'
                        : '图片入库中'
                      : labels[batch.state]
                  }}</NTag
                >
              </div>
              <div class="batch-results">
                <span :class="{ 'batch-success': batch.succeeded }"
                  >成功 <b>{{ batch.succeeded }}</b></span
                ><span
                  >重复 <b>{{ batch.duplicate }}</b></span
                ><span :class="{ 'text-danger': batch.failed }"
                  >失败 <b>{{ batch.failed }}</b></span
                >
              </div>
              <div class="batch-actions">
                <NButton
                  v-if="batch.duplicate || batch.failed"
                  text
                  type="primary"
                  @click="showIssues(batch)"
                >
                  查看明细</NButton
                ><NButton
                  v-if="
                    batch.state === 'uploading' &&
                    (batch.total || batch.video?.sha256) &&
                    !(project.archived || !runsModels(project))
                  "
                  :disabled="
                    handling === batch.id ||
                    activeUpload?.id === batch.id ||
                    activeVideoId === batch.id
                  "
                  @click="action(batch, 'submit')"
                >
                  处理已上传文件</NButton
                ><NButton
                  v-if="
                    ['uploading', 'queued', 'running'].includes(batch.state) &&
                    !(project.archived || !runsModels(project))
                  "
                  :disabled="
                    handling === batch.id ||
                    activeUpload?.id === batch.id ||
                    activeVideoId === batch.id
                  "
                  @click="action(batch, 'cancel')"
                >
                  取消批次
                </NButton>
                <RouterLink
                  v-if="batch.succeeded"
                  v-slot="{ href, navigate }"
                  custom
                  :to="{ path: `/projects/${project.id}/images`, query: { batch: batch.id } }"
                  ><NButton tag="a" text type="primary" :href="href" @click="navigate"
                    >查看图片</NButton
                  ></RouterLink
                >
              </div>
            </div>
            <NAlert v-if="batch.video?.error" type="error" :show-icon="false" class="feedback"
              >{{ batch.video.error }}。已成功入库的图片会保留，可调整参数后新建批次重试。</NAlert
            >
            <ImportProgress
              v-if="
                activeImport(batch) && activeUpload?.id !== batch.id && activeVideoId !== batch.id
              "
              v-bind="batchProgress(batch)"
            />
          </section>
        </div>
      </section>
    </div>
    <AppDialog v-if="issueBatch" title="导入明细" wide @close="issueBatch = null"
      ><div class="dialog-body">
        <p>{{ issueBatch.name }}</p>
        <NAlert v-if="issueError" class="feedback" type="error" :show-icon="false" role="alert">{{
          issueError
        }}</NAlert>
        <div class="table-wrap">
          <NTable :bordered="false" :single-line="true">
            <thead>
              <tr>
                <th>文件名称</th>
                <th>结果</th>
                <th>原因</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="item in issues" :key="item.id">
                <td>{{ item.filename }}</td>
                <td>{{ item.state === 'duplicate' ? '重复' : '失败' }}</td>
                <td>{{ item.error }}</td>
              </tr>
            </tbody>
          </NTable>
        </div>
        <PagePagination
          :page="issuePage"
          :page-size="issuePageSize"
          :total="issueTotal"
          :busy="issueLoading"
          @change="showIssues(issueBatch!, $event)"
          @size-change="
            ($event) => {
              issuePageSize = $event
              showIssues(issueBatch!, 1)
            }
          "
        /></div
    ></AppDialog>
  </div>
</template>
