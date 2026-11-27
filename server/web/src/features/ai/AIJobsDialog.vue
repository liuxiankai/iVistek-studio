<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router'
import { NAlert, NButton, NCheckbox, NFormItem, NProgress, NSelect } from 'naive-ui'
import AppDialog from '../../components/AppDialog.vue'
import AnnotationCanvas from '../annotations/AnnotationCanvas.vue'
import { annotationPath, type AnnotationDocument, type Box } from '../annotations/api'
import { categoryLabel, imageUrl, projectPath, type Category } from '../projects/api'
import { message, request } from '../../lib/http'
import { aiStates, type AISettings, type AIItem, type AIJob, type JobSummary } from './api'
const props = defineProps<{
  projectId: string
  imageIds: string[]
  currentOnly?: boolean
  readonly?: boolean
  embedded?: boolean
  initialJob?: string
}>()
const emit = defineEmits<{ close: []; saved: []; 'selected-job': [job: string] }>()
const path = `${projectPath(props.projectId)}/ai`
const settings = ref<AISettings>(),
  categories = ref<Category[]>([]),
  selectedCategories = ref<string[]>([])
const allowed = ref(false),
  busy = ref(false),
  error = ref(''),
  jobs = ref<JobSummary[]>([]),
  job = ref<AIJob>()
const activeJob = ref(props.initialJob || ''),
  review = ref<AIItem>(),
  document = ref<AnnotationDocument>(),
  boxes = ref<Box[]>([]),
  selected = ref('')
const requestId = ref(crypto.randomUUID()),
  reviewMutation = ref(crypto.randomUUID())
const controller = new AbortController()
const init = { signal: controller.signal }
let timer: ReturnType<typeof setTimeout> | undefined
let closed = false
let refreshSequence = 0
const categoryOptions = computed(() =>
  categories.value.map((c) => ({ label: categoryLabel(c), value: c.id })),
)
const running = computed(() => job.value && ['queued', 'running'].includes(job.value.state))
const selectedBox = computed(() => boxes.value.find((b) => b.id === selected.value))
const progress = computed(() =>
  job.value?.items.length
    ? Math.round(
        (100 * job.value.items.filter((i) => !['queued', 'running'].includes(i.state)).length) /
          job.value.items.length,
      )
    : 0,
)
watch([selectedCategories, () => settings.value?.revision], () => {
  requestId.value = crypto.randomUUID()
})
watch(
  boxes,
  () => {
    reviewMutation.value = crypto.randomUUID()
  },
  { deep: true },
)
async function load() {
  error.value = ''
  try {
    const [s, c, p] = await Promise.all([
      request<AISettings>('/system/ai', init),
      request<Category[]>(`${projectPath(props.projectId)}/categories`, init),
      request<{ allowed: boolean }>(`${path}/policy`, init),
    ])
    settings.value = s
    categories.value = c
    allowed.value = p.allowed
    selectedCategories.value = c.slice(0, 20).map((c) => c.id)
    await refresh()
  } catch (e) {
    if (!closed) error.value = message(e)
  }
}
async function refresh() {
  const sequence = ++refreshSequence
  const list = await request<JobSummary[]>(
    `${path}/jobs${props.currentOnly && props.imageIds[0] ? `?image_id=${props.imageIds[0]}` : ''}`,
    init,
  )
  if (sequence !== refreshSequence || closed) return
  jobs.value = list
  if (!activeJob.value) activeJob.value = jobs.value[0]?.id ?? ''
  const id = activeJob.value
  if (job.value?.id !== id) job.value = undefined
  if (id) {
    const detail = await request<AIJob>(`${path}/jobs/${encodeURIComponent(id)}`, init)
    if (sequence !== refreshSequence || closed || activeJob.value !== id) return
    job.value = detail
    emit('selected-job', id)
  } else job.value = undefined
}
watch(
  () => props.initialJob,
  (id) => {
    if (!props.embedded || (id || '') === activeJob.value) return
    activeJob.value = id || ''
    job.value = undefined
    review.value = undefined
    void act(refresh)
  },
)
// A full-page review must not silently lose edits through sidebar or browser navigation.
function canLeave() {
  return (
    !props.embedded ||
    (!busy.value &&
      (!review.value || window.confirm('正在审核候选，离开会放弃本次尚未确认的修改。是否离开？')))
  )
}
onBeforeRouteLeave(canLeave)
onBeforeRouteUpdate((to, from) => {
  if (to.path === from.path && to.query.job === from.query.job) return true
  // Reflect the task already selected in this page, including after a manual refresh.
  if (to.path === from.path && to.query.job === activeJob.value && !review.value) return true
  return canLeave()
})
async function act(work: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    await work()
  } catch (e) {
    if (!closed) error.value = message(e)
  } finally {
    busy.value = false
  }
}
async function create() {
  await act(async () => {
    if (!settings.value) return
    const result = await request<{ id: string }>(`${path}/jobs`, {
      ...init,
      method: 'POST',
      body: JSON.stringify({
        request_id: requestId.value,
        image_ids: props.imageIds,
        category_ids: selectedCategories.value,
        settings_revision: settings.value.revision,
      }),
    })
    activeJob.value = result.id
    requestId.value = crypto.randomUUID()
    await refresh()
  })
}
async function setPolicy(value: boolean) {
  await act(async () => {
    allowed.value = (
      await request<{ allowed: boolean }>(`${path}/policy`, {
        ...init,
        method: 'PUT',
        body: JSON.stringify({ allowed: value }),
      })
    ).allowed
  })
}
async function openReview(item: AIItem) {
  await act(async () => {
    const [doc, c] = await Promise.all([
      request<AnnotationDocument>(annotationPath(props.projectId, item.image_id), init),
      request<Category[]>(`${projectPath(props.projectId)}/categories`, init),
    ])
    document.value = doc
    categories.value = c
    review.value = item
    boxes.value = (item.result.boxes ?? []).map((box) => ({ ...box }))
    selected.value = ''
    reviewMutation.value = crypto.randomUUID()
  })
}
function changeBoxes(value: Box[]) {
  const ids = new Set(review.value?.result.boxes?.map((b) => b.id))
  boxes.value = value.filter((b) => ids.has(b.id))
}
function changeCategory(category: string) {
  boxes.value = boxes.value.map((b) =>
    b.id === selected.value ? { ...b, category_id: category } : b,
  )
}
async function saveReview() {
  await act(async () => {
    if (!review.value || !document.value) return
    await request(`${path}/jobs/${activeJob.value}/items/${review.value.id}/review`, {
      ...init,
      method: 'POST',
      body: JSON.stringify({
        mutation_id: reviewMutation.value,
        revision: document.value.revision,
        boxes: boxes.value,
      }),
    })
    review.value = undefined
    emit('saved')
    await refresh()
  })
}
async function poll() {
  if (closed) return
  if (!busy.value && !review.value) {
    try {
      await refresh()
    } catch (e) {
      if (!closed) error.value = message(e)
    }
  }
  if (!closed) timer = setTimeout(poll, 3000)
}
onMounted(async () => {
  await load()
  if (!closed) timer = setTimeout(poll, 3000)
})
onUnmounted(() => {
  closed = true
  controller.abort()
  clearTimeout(timer)
})
</script>
<template>
  <component
    :is="embedded ? 'section' : AppDialog"
    v-bind="embedded ? {} : { title: 'AI 样例辅助标注', wide: true, busy }"
    @close="emit('close')"
  >
    <div class="dialog-body ai-job-body" :class="{ 'ai-job-page': embedded }">
      <NAlert v-if="error" type="error" :show-icon="false" role="alert">{{ error }}</NAlert>
      <template v-if="review && document">
        <NAlert v-if="job?.stale_categories?.length" type="warning" :show-icon="false"
          >以下类别或参考资料在生成后已变化，请重新核对：{{
            job.stale_categories.join('、')
          }}</NAlert
        >
        <div class="ai-job-heading">
          <div>
            <strong>{{ review.filename }}</strong>
            <p>灰框为已有标注；彩色虚线为待审核候选。可拖动、缩放、改类别或删除候选。</p>
          </div>
          <NButton :disabled="busy" @click="review = undefined">返回任务</NButton>
        </div>
        <NAlert v-if="review.revision !== document.revision" type="warning" :show-icon="false"
          >生成后正式标注已变化。以下已载入最新标注，请重新对照后决定是否采纳。</NAlert
        >
        <NAlert v-if="review.result.outcome !== 'candidates'" type="info" :show-icon="false">{{
          review.result.outcome === 'uncertain'
            ? 'AI 无法确定，请人工检查。'
            : '未生成候选框，不代表图片无目标。'
        }}</NAlert>
        <p v-if="review.result.note" class="section-note">AI 说明：{{ review.result.note }}</p>
        <div class="ai-review-grid">
          <div class="ai-review-canvas">
            <AnnotationCanvas
              :key="review.id"
              :src="imageUrl(projectId, review.image_id, 'original')"
              :width="review.width"
              :height="review.height"
              :boxes="boxes"
              :context-boxes="document.objects"
              :candidate-style="true"
              :allow-draw="false"
              :categories="categories"
              :category="''"
              :selected="selected"
              :readonly="busy || readonly === true"
              @change="changeBoxes"
              @select="selected = $event"
              @category="changeCategory"
            />
          </div>
          <aside class="ai-candidates">
            <strong>待采纳 {{ boxes.length }} 个</strong>
            <p class="section-note">修改后需点击下方确认，才会保存为正式标注。</p>
            <NSelect
              v-if="selectedBox"
              :value="selectedBox.category_id"
              :options="categoryOptions"
              :disabled="busy"
              @update:value="changeCategory"
            />
            <article
              v-for="(box, index) in boxes"
              :key="box.id"
              :class="{ active: selected === box.id }"
            >
              <NButton text @click="selected = box.id"
                >{{ index + 1 }} ·
                {{
                  categories.find((c) => c.id === box.category_id)?.name || '类别已删除'
                }}</NButton
              ><NButton
                text
                type="error"
                :disabled="busy"
                @click="boxes = boxes.filter((b) => b.id !== box.id)"
                >拒绝</NButton
              >
            </article>
            <NButton :disabled="busy || !boxes.length" @click="boxes = []">拒绝全部候选</NButton>
          </aside>
        </div>
        <NButton type="primary" :disabled="busy || readonly" :loading="busy" @click="saveReview">{{
          boxes.length ? `确认采纳 ${boxes.length} 个候选` : '完成审核，不新增标注'
        }}</NButton>
      </template>
      <template v-else>
        <div v-if="settings" class="ai-job-create">
          <div>
            <strong>当前服务：{{ settings.model || '尚未配置' }}</strong>
            <p class="section-note">
              {{ settings.base_url || '请先到系统设置页面配置 AI 服务。' }}
              <RouterLink to="/system/settings">配置 AI 服务</RouterLink>
            </p>
          </div>
          <NAlert v-if="!settings.enabled" type="info" :show-icon="false"
            >AI 服务尚未启用。可先在类别与样例中准备参考资料。</NAlert
          >
          <NCheckbox :checked="allowed" :disabled="busy || readonly" @update:checked="setPolicy"
            >允许本项目向所配置 AI 服务发送待标注图片、类别说明和参考样例</NCheckbox
          >
          <p class="section-note">
            撤销允许会取消未完成任务，已经发送的请求无法撤回。候选结果只有审核后才进入训练数据。
          </p>
          <template v-if="imageIds.length">
            <NFormItem label="本次识别类别（每类需至少一张正向样例）"
              ><NSelect
                v-model:value="selectedCategories"
                multiple
                :options="categoryOptions"
                :disabled="busy || readonly"
            /></NFormItem>
            <NButton
              type="primary"
              :disabled="
                busy ||
                readonly ||
                !allowed ||
                !settings.enabled ||
                !selectedCategories.length ||
                selectedCategories.length > 20 ||
                imageIds.length > 50
              "
              :loading="busy"
              @click="create"
              >为所选 {{ imageIds.length }} 张图片生成候选</NButton
            >
            <p class="section-note">
              单次最多 50 张图片、20 个类别和 40 张参考图。关闭窗口不影响后台处理。
            </p>
          </template>
        </div>
        <div class="ai-job-heading">
          <strong>最近任务</strong><NButton :disabled="busy" @click="act(refresh)">刷新</NButton>
        </div>
        <NSelect
          v-model:value="activeJob"
          :disabled="busy"
          :options="
            jobs.map((j) => ({
              label: `${new Date(j.created_at).toLocaleString()} · ${j.completed}/${j.total} · ${aiStates[j.state] || j.state}`,
              value: j.id,
            }))
          "
          placeholder="暂无 AI 任务"
          @update:value="act(refresh)"
        />
        <p v-if="!jobs.length" class="section-note">
          暂无 AI 任务。请先在类别与样例中准备参考资料，再到图片数据选择图片创建任务。
        </p>
        <template v-if="job">
          <div class="ai-job-heading">
            <span>{{ job.model }} · {{ aiStates[job.state] }}</span
            ><NButton
              v-if="running"
              :disabled="busy"
              @click="
                act(async () => {
                  await request(`${path}/jobs/${job!.id}/cancel`, { ...init, method: 'POST' })
                  await refresh()
                })
              "
              >取消任务</NButton
            >
          </div>
          <NProgress type="line" :percentage="progress" :status="running ? 'default' : 'success'" />
          <div class="ai-item-list">
            <article v-for="item in job.items" :key="item.id">
              <img :src="imageUrl(projectId, item.image_id, 'thumbnail')" alt="任务图片" />
              <div>
                <strong>{{ item.filename }}</strong>
                <p>
                  {{ aiStates[item.state] }} ·
                  {{
                    item.reviewed
                      ? '已审核'
                      : item.state === 'succeeded'
                        ? '待审核'
                        : `尝试 ${item.attempts} 次`
                  }}
                </p>
                <p v-if="item.error" class="ai-error">{{ item.error }}</p>
                <p v-if="item.result.usage" class="section-note">
                  输入 / 输出 Token：{{ item.result.usage.prompt_tokens ?? '未知' }} /
                  {{ item.result.usage.completion_tokens ?? '未知' }}
                </p>
              </div>
              <NButton
                v-if="item.state === 'succeeded' && !item.reviewed"
                :disabled="busy || readonly"
                @click="openReview(item)"
                >审核候选</NButton
              ><NButton
                v-if="['failed', 'interrupted'].includes(item.state)"
                :disabled="busy || readonly"
                @click="
                  act(async () => {
                    await request(`${path}/jobs/${job!.id}/items/${item.id}/retry`, {
                      ...init,
                      method: 'POST',
                    })
                    await refresh()
                  })
                "
                >重试（可能计费）</NButton
              >
            </article>
          </div>
        </template>
      </template>
    </div>
    <footer v-if="!embedded" class="dialog-footer">
      <NButton :disabled="busy" @click="emit('close')">关闭</NButton>
    </footer>
  </component>
</template>
<style scoped>
.ai-job-body {
  display: flex;
  flex-direction: column;
  gap: 16px;
  max-height: 76vh;
  overflow: auto;
}
.ai-job-page {
  max-height: none;
  overflow: visible;
  padding: 0;
}
.ai-job-create {
  padding: 18px;
  border: 1px solid var(--border);
  border-radius: 12px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.ai-job-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
}
.ai-job-heading p {
  font-size: 12px;
  color: var(--text-muted);
}
.ai-review-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 220px;
  gap: 16px;
}
.ai-review-canvas {
  height: 460px;
  display: flex;
  min-width: 0;
  overflow: hidden;
}
.ai-candidates {
  max-height: 460px;
  overflow: auto;
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.ai-candidates article {
  display: flex;
  justify-content: space-between;
  padding: 8px;
  border: 1px solid var(--border);
  border-radius: 6px;
}
.ai-candidates article.active {
  border-color: var(--primary-color, #3468db);
}
.ai-item-list article {
  display: flex;
  align-items: center;
  gap: 14px;
  padding: 12px 0;
  border-bottom: 1px solid var(--border);
}
.ai-item-list img {
  width: 80px;
  height: 56px;
  object-fit: contain;
  background: var(--surface);
  border-radius: 6px;
}
.ai-item-list article > div {
  flex: 1;
  min-width: 0;
  overflow-wrap: anywhere;
}
.ai-item-list p {
  margin: 4px 0;
  font-size: 12px;
}
.ai-error {
  color: var(--error-color, #b42318);
}
</style>
