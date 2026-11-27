<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { NAlert, NButton, NCheckbox, NInput, NSelect } from 'naive-ui'
import {
  ArrowUp,
  Square,
  Plus,
  MessageSquare,
  FolderOpen,
  ChartNoAxesCombined,
  ScanLine,
  ChevronDown,
  Settings2,
  PanelLeftClose,
  PanelLeftOpen,
} from '@lucide/vue'
import { message, request } from '../../lib/http'
import { type Conversation, type ConversationDetail, type Turn, states } from './api'
import ActionCard from './ActionCard.vue'
import MarkdownMessage from './MarkdownMessage.vue'
const props = withDefaults(
  defineProps<{
    contextProjectId?: string
    contextProjectName?: string
    images?: string[]
    initialThread?: string
    full?: boolean
    visible?: boolean
  }>(),
  {
    contextProjectId: '',
    contextProjectName: '',
    images: () => [],
    initialThread: '',
    full: false,
    visible: true,
  },
)
const emit = defineEmits<{ thread: [id: string]; clearContext: [] }>()
const base = '/assistant'
const conversations = ref<Conversation[]>([]),
  current = ref(props.initialThread),
  detail = ref<ConversationDetail>()
const text = ref(''),
  allowed = ref(false),
  busy = ref(false),
  error = ref(''),
  initialized = ref(false)
const selection = ref([...props.images]),
  scroller = ref<HTMLElement>()
const controller = new AbortController(),
  init = { signal: controller.signal }
let closed = false,
  timer: ReturnType<typeof setTimeout> | undefined,
  sequence = 0
let pending:
  | {
      request_id: string
      message: string
      selected_images: string[]
      context_project_id: string | null
      allow_project_context: true
    }
  | undefined
let newThreadId = crypto.randomUUID()
let newThreadTitle = ''
let retryMessage: { turn: string; body: NonNullable<typeof pending> } | undefined
const active = computed(
  () => detail.value?.turns.some((t) => ['queued', 'running'].includes(t.state)) ?? false,
)
const historyOpen = ref(true)
const historyOptions = computed(() =>
  conversations.value.map((c) => ({ label: c.title, value: c.id })),
)
const pinned = ref(true)
const streamState = ref<'idle' | 'connected' | 'reconnecting'>('idle')
let events: EventSource | undefined
const currentTitle = computed(
  () => conversations.value.find((c) => c.id === current.value)?.title || '新对话',
)
const examples = [
  {
    icon: FolderOpen,
    title: '查看项目',
    text: '我们有哪些项目？',
    description: '了解项目、图片和标注情况',
  },
  {
    icon: ChartNoAxesCombined,
    title: '分析模型',
    text: '帮我分析一个项目的模型效果',
    description: '结合训练记录与验证指标分析',
  },
  {
    icon: ScanLine,
    title: '准备任务',
    text: '帮我标注一个项目，然后训练和验证',
    description: '按阶段准备参数，确认后执行',
  },
]
function trackScroll() {
  const el = scroller.value
  if (el) pinned.value = el.scrollHeight - el.scrollTop - el.clientHeight < 100
}
async function followOutput(force = false) {
  if (!force && !pinned.value) return
  await nextTick()
  scroller.value?.scrollTo({ top: scroller.value.scrollHeight, behavior: 'instant' })
  pinned.value = true
}
function disconnect() {
  events?.close()
  events = undefined
  streamState.value = 'idle'
}
function connectStream() {
  if (events || closed || !props.visible || !current.value || !active.value) return
  const id = current.value
  const source = new EventSource(`/api${base}/threads/${id}/events`)
  events = source
  source.addEventListener('snapshot', (event) => {
    if (closed || events !== source || current.value !== id) return
    try {
      const value = JSON.parse((event as MessageEvent<string>).data) as ConversationDetail
      if (value.id !== id || !Array.isArray(value.turns) || !Array.isArray(value.actions))
        throw new Error('invalid snapshot')
      ++sequence // A slower polling response must not overwrite fresher streamed content.
      detail.value = value
      streamState.value = 'connected'
      void followOutput()
    } catch {
      disconnect()
      streamState.value = 'reconnecting'
    }
  })
  source.addEventListener('complete', () => {
    if (events === source) disconnect()
  })
  source.onerror = () => {
    if (events !== source) return
    disconnect()
    streamState.value = 'reconnecting'
    // The existing status poll restores the snapshot and reopens the stream. Never resend.
  }
}
const storageKey = 'ivistek.assistant'
function remember() {
  try {
    if (current.value) sessionStorage.setItem(storageKey, current.value)
  } catch {
    /* Storage is optional. */
  }
}
async function loadDetail() {
  const id = current.value,
    version = ++sequence
  if (!id) {
    detail.value = undefined
    return
  }
  const result = await request<ConversationDetail>(`${base}/threads/${id}`, init)
  if (closed || current.value !== id || sequence !== version) return
  detail.value = result
  void followOutput()
  if (active.value) connectStream()
  else disconnect()
}
async function loadThreads() {
  conversations.value = await request<Conversation[]>(`${base}/threads`, init)
}
async function work(fn: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    await fn()
  } catch (e) {
    if (!closed) error.value = message(e)
  } finally {
    busy.value = false
  }
}
async function choose(id: string) {
  await work(async () => {
    current.value = id
    disconnect()
    pinned.value = true
    pending = undefined
    detail.value = undefined
    remember()
    emit('thread', id)
    await loadDetail()
  })
}
async function newConversation() {
  newThreadTitle ||= text.value.slice(0, 40) || '新对话'
  const result = await request<{ id: string }>(`${base}/threads`, {
    ...init,
    method: 'POST',
    body: JSON.stringify({ request_id: newThreadId, title: newThreadTitle }),
  })
  newThreadId = crypto.randomUUID()
  newThreadTitle = ''
  pending = undefined
  current.value = result.id
  disconnect()
  pinned.value = true
  detail.value = undefined
  remember()
  emit('thread', result.id)
  await loadThreads()
}
async function send() {
  if (!text.value.trim() || !allowed.value || active.value) return
  await work(async () => {
    if (!current.value) await newConversation()
    const input = text.value.trim()
    if (
      !pending ||
      pending.message !== input ||
      pending.context_project_id !== (props.contextProjectId || null) ||
      JSON.stringify(pending.selected_images) !== JSON.stringify(selection.value)
    )
      pending = {
        request_id: crypto.randomUUID(),
        message: input,
        selected_images: [...selection.value],
        context_project_id: props.contextProjectId || null,
        allow_project_context: true,
      }
    await request(`${base}/threads/${current.value}/messages`, {
      ...init,
      method: 'POST',
      body: JSON.stringify(pending),
    })
    pending = undefined
    text.value = ''
    pinned.value = true
    await loadDetail()
    await nextTick()
    void followOutput(true)
  })
}
async function decide(id: string, decision: 'confirm' | 'reject') {
  await work(async () => {
    try {
      await request(`${base}/actions/${id}/decision`, {
        ...init,
        method: 'POST',
        body: JSON.stringify({ decision }),
        timeoutMs: 65000,
      })
    } finally {
      await loadDetail()
    }
  })
}
async function retry(turn: Turn) {
  if (
    !allowed.value ||
    active.value ||
    detail.value?.turns.at(-1)?.id !== turn.id ||
    !['failed', 'interrupted'].includes(turn.state)
  )
    return
  await work(async () => {
    if (retryMessage?.turn !== turn.id)
      retryMessage = {
        turn: turn.id,
        body: {
          request_id: crypto.randomUUID(),
          message: turn.input.message,
          selected_images: [...turn.input.selected_images],
          context_project_id: turn.input.context_project_id || null,
          allow_project_context: true,
        },
      }
    await request(`${base}/threads/${current.value}/messages`, {
      ...init,
      method: 'POST',
      body: JSON.stringify(retryMessage.body),
    })
    // Keep this ID if the acknowledgement or the following refresh is lost.
    // A repeated click must retrieve the same turn, never create another paid request.
    pinned.value = true
    await loadDetail()
    void followOutput(true)
  })
}
async function cancel(id: string) {
  await work(async () => {
    await request(`${base}/actions/${id}/cancel-task`, { ...init, method: 'POST' })
    await loadDetail()
  })
}
async function stop() {
  await work(async () => {
    await request(`${base}/threads/${current.value}/stop`, { ...init, method: 'POST' })
    await loadDetail()
  })
}
async function poll() {
  if (closed) return
  if (!busy.value && props.visible) {
    try {
      await loadDetail()
    } catch (e) {
      if (!closed) error.value = message(e)
    }
  }
  if (!closed) timer = setTimeout(poll, 3000)
}
onMounted(async () => {
  await work(async () => {
    await loadThreads()
    if (!current.value) {
      try {
        const saved = sessionStorage.getItem(storageKey)
        if (conversations.value.some((c) => c.id === saved)) current.value = saved || ''
      } catch {
        /* Optional. */
      }
    }
    if (!current.value) current.value = conversations.value[0]?.id || ''
    await loadDetail()
    if (current.value) emit('thread', current.value)
  })
  initialized.value = true
  if (!closed) timer = setTimeout(poll, 3000)
})
watch(
  () => props.images,
  (value) => {
    selection.value = [...value]
  },
)
watch(
  () => props.initialThread,
  (value) => {
    if (initialized.value && value && value !== current.value) void choose(value)
  },
)
watch(
  () => props.visible,
  (value) => {
    if (!value) disconnect()
    else if (initialized.value)
      void work(async () => {
        await loadThreads()
        await loadDetail()
      })
  },
)
watch(
  () => props.full,
  () => {
    void followOutput()
  },
)
onUnmounted(() => {
  closed = true
  controller.abort()
  clearTimeout(timer)
  disconnect()
})
</script>
<template>
  <section
    class="assistant-panel"
    :class="{
      'assistant-full': full,
      'history-hidden': !full || !historyOpen,
      'assistant-compact': !full,
    }"
    aria-label="全局 AI 助手"
  >
    <div class="history-slot" :inert="!full || !historyOpen" :aria-hidden="!full || !historyOpen">
      <Transition name="history-reveal">
        <aside v-show="full && historyOpen" class="assistant-history">
          <div class="history-heading">
            <span>对话</span
            ><NButton text aria-label="收起对话历史" @click="historyOpen = false"
              ><PanelLeftClose :size="17"
            /></NButton>
          </div>
          <NButton
            class="new-conversation"
            :disabled="busy"
            @click="
              work(async () => {
                await newConversation()
                await loadDetail()
              })
            "
            ><Plus :size="16" />新对话</NButton
          >
          <div class="history-label">最近对话</div>
          <nav class="conversation-list" aria-label="对话历史">
            <button
              v-for="conversation in conversations"
              :key="conversation.id"
              type="button"
              :class="{ selected: current === conversation.id }"
              :aria-current="current === conversation.id ? 'page' : undefined"
              :disabled="busy"
              :title="conversation.title"
              @click="choose(conversation.id)"
            >
              <MessageSquare :size="15" /><span>{{ conversation.title }}</span>
            </button>
            <p v-if="!conversations.length" class="history-empty">
              开始一次对话，记录会保存在这里。
            </p>
          </nav>
          <div class="history-footer">
            <span class="history-brand">iVistek AI</span>
            <p>从项目数据出发<br />协助完成模型开发</p>
            <RouterLink to="/system/settings"><Settings2 :size="14" />模型与服务设置</RouterLink>
          </div>
        </aside>
      </Transition>
    </div>
    <div class="assistant-chat">
      <div v-if="!full" class="compact-window-heading">
        <span><MessageSquare :size="16" />AI 助手</span>
        <div class="window-controls"><slot name="window-controls" /></div>
      </div>
      <header class="chat-heading">
        <template v-if="!full"
          ><NSelect
            aria-label="选择历史对话"
            :value="current || null"
            :options="historyOptions"
            placeholder="选择历史对话"
            :disabled="busy"
            @update:value="choose"
          /><NButton
            :disabled="busy"
            size="small"
            @click="
              work(async () => {
                await newConversation()
                await loadDetail()
              })
            "
            ><Plus :size="14" />新对话</NButton
          ></template
        >
        <div v-else class="chat-heading-title">
          <NButton v-if="!historyOpen" text aria-label="展开对话历史" @click="historyOpen = true"
            ><PanelLeftOpen :size="17"
          /></NButton>
          <strong>{{ currentTitle }}</strong>
        </div>
        <span v-if="full" class="chat-status" role="status"
          ><i :class="{ working: active }" />{{
            active ? (streamState === 'reconnecting' ? '正在恢复连接' : '正在处理') : '全局工作台'
          }}</span
        >
        <div v-if="full" class="window-controls"><slot name="window-controls" /></div>
      </header>
      <NAlert v-if="error" class="chat-error" type="error" :show-icon="false"
        >{{ error }} <RouterLink to="/system/settings">AI 服务设置</RouterLink></NAlert
      >
      <div ref="scroller" class="assistant-messages" @scroll="trackScroll">
        <div class="message-column">
          <div v-if="!detail?.turns.length" class="assistant-empty">
            <div class="assistant-emblem"><MessageSquare :size="26" /></div>
            <span class="welcome-eyebrow">iVistek Studio · AI 助手</span>
            <h2>今天想完成什么？</h2>
            <p>查询项目、分析模型，或者一起准备下一次训练。</p>
            <div class="suggestion-grid">
              <button
                v-for="example in examples"
                :key="example.text"
                type="button"
                :aria-label="example.text"
                :disabled="busy"
                @click="text = example.text"
              >
                <component :is="example.icon" :size="20" /><strong>{{ example.title }}</strong
                ><span>{{ example.description }}</span>
              </button>
            </div>
            <div class="welcome-note">任务执行前会列出目标项目和参数，由你确认。</div>
          </div>
          <article v-for="turn in detail?.turns" :key="turn.id" class="assistant-turn">
            <div class="user-row">
              <div class="assistant-user">
                {{ turn.input.message
                }}<small v-if="turn.input.selected_images.length"
                  >附带 {{ turn.input.selected_images.length }} 张选中图片</small
                >
              </div>
            </div>
            <div class="assistant-reply">
              <div class="reply-heading">
                <span class="reply-avatar"><MessageSquare :size="15" /></span
                ><strong>iVistek</strong
                ><span v-if="['queued', 'running'].includes(turn.state)" class="generation-label">{{
                  turn.state === 'queued' ? '等待处理' : '正在生成'
                }}</span
                ><span v-else-if="turn.state !== 'succeeded'" class="generation-label">{{
                  states[turn.state] || turn.state
                }}</span>
              </div>
              <div class="reply-body">
                <MarkdownMessage v-if="turn.answer" :text="turn.answer" />
                <div v-if="['queued', 'running'].includes(turn.state)" class="generation-state">
                  <span class="stream-cursor" /><span>{{
                    turn.answer
                      ? '正在继续生成…'
                      : turn.trace.length
                        ? '正在整理查询结果…'
                        : '正在理解请求并查询资料…'
                  }}</span>
                </div>
                <NAlert v-if="turn.error" type="warning" :show-icon="false"
                  >{{ turn.error
                  }}<span v-if="turn.answer && turn.state !== 'succeeded'">
                    上方为未完成回复，请勿视为最终结论。</span
                  ></NAlert
                >
                <NButton
                  v-if="
                    ['failed', 'interrupted'].includes(turn.state) &&
                    detail?.turns.at(-1)?.id === turn.id
                  "
                  size="small"
                  :disabled="busy || active || !allowed"
                  title="使用原消息和原项目、图片范围再次请求 AI 服务，可能计费"
                  @click="retry(turn)"
                  >重试此消息</NButton
                >
                <details
                  v-if="turn.trace.length || turn.usage.prompt_tokens !== undefined"
                  class="reply-details"
                >
                  <summary>操作记录 · {{ turn.trace.length }} 项</summary>
                  <p v-for="(step, i) in turn.trace" :key="i">
                    {{ step.title }} ·
                    {{
                      step.state === 'read'
                        ? '已查询'
                        : step.state === 'failed'
                          ? '未完成'
                          : '等待确认'
                    }}<span v-if="step.error">：{{ step.error }}</span>
                  </p>
                  <small v-if="turn.usage.prompt_tokens !== undefined"
                    >输入 {{ turn.usage.prompt_tokens }} / 输出
                    {{ turn.usage.completion_tokens ?? '未知' }} Token</small
                  >
                </details>
                <ActionCard
                  v-for="action in detail?.actions.filter((a) => a.turn_id === turn.id)"
                  :key="action.id"
                  :action="action"
                  :busy="busy"
                  @decide="decide"
                  @cancel="cancel"
                />
              </div>
            </div>
          </article>
        </div>
      </div>
      <div class="composer-area">
        <NButton
          v-if="!pinned"
          class="latest-message"
          size="small"
          round
          @click="followOutput(true)"
          ><ChevronDown :size="14" />回到最新回复</NButton
        >
        <div class="composer-column">
          <div v-if="contextProjectId || selection.length" class="composer-context">
            <div v-if="contextProjectId" class="context-item">
              <FolderOpen :size="14" /><span :title="contextProjectName || contextProjectId">{{
                contextProjectName || contextProjectId
              }}</span
              ><NButton text size="tiny" :disabled="busy" @click="emit('clearContext')"
                >清除项目上下文</NButton
              >
            </div>
            <div v-if="selection.length" class="context-item">
              <span>本次附带 {{ selection.length }} 张选中图片</span
              ><NButton text size="tiny" :disabled="busy" @click="selection = []">清除范围</NButton>
            </div>
          </div>
          <div class="composer-box">
            <NInput
              v-model:value="text"
              type="textarea"
              placeholder="描述你希望完成的操作，Ctrl+Enter 发送"
              :maxlength="4000"
              :autosize="{ minRows: 2, maxRows: 5 }"
              :disabled="busy"
              @keydown.ctrl.enter.prevent="send"
            />
            <div class="composer-actions">
              <span>Markdown 输出<span class="composer-key">Ctrl + Enter 发送</span></span>
              <NButton v-if="active" round :disabled="busy" @click="stop"
                ><Square :size="13" />停止本轮</NButton
              >
              <NButton
                v-else
                type="primary"
                round
                :disabled="busy || !allowed || !text.trim()"
                :loading="busy"
                @click="send"
                ><ArrowUp :size="16" />发送</NButton
              >
            </div>
          </div>
          <div class="composer-consent">
            <NCheckbox v-model:checked="allowed" :disabled="busy"
              >允许将本次对话及必要的项目文字资料发送至所配置的 AI 服务</NCheckbox
            ><span>执行须确认 · 标注须审核</span>
          </div>
        </div>
      </div>
    </div>
  </section>
</template>
<style scoped src="./assistant.css"></style>
