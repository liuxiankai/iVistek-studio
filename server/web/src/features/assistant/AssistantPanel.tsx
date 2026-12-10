import { Disclosure } from '../../components/Disclosure'
import { BusinessGrid } from '../../components/BusinessGrid'
import { Flex, Button, Typography } from 'antd'
import {
  ArrowUp,
  ChartNoAxesCombined,
  ChevronDown,
  FolderOpen,
  MessageSquare,
  PanelLeftClose,
  PanelLeftOpen,
  Plus,
  ScanLine,
  Settings2,
  Square,
} from 'lucide-react'
import {
  ActionButton,
  AlertBox,
  CheckInput,
  DynamicIcon,
  SelectInput,
  TextInput,
} from '../../components/controls'
import { message, request } from '../../lib/http'
import { RouteLink } from '../../lib/navigation'
import {
  afterMount,
  afterPaint,
  derive,
  observe,
  onDispose,
  state,
  view,
} from '../../lib/viewModel'
import ActionCard from './ActionCard'
import { type Conversation, type ConversationDetail, type Turn, states } from './api'
import MarkdownMessage from './MarkdownMessage'

type Props = {
  contextProjectId?: string
  contextProjectName?: string
  images?: string[]
  initialThread?: string
  full?: boolean
  visible?: boolean
} & { onThread?: (...args: [id: string]) => void; onClearContext?: (...args: []) => void }
export default view<Props>((input) => {
  const defaults = {
    contextProjectId: '',
    contextProjectName: '',
    images: [],
    initialThread: '',
    full: false,
    visible: true,
  }
  const props = new Proxy(input, {
    get(target, key) {
      return Reflect.get(target, key) ?? Reflect.get(defaults, key)
    },
  }) as typeof input & Required<Pick<Props, keyof typeof defaults>>
  const base = '/assistant'
  const conversations = state<Conversation[]>([]),
    current = state(props.initialThread),
    detail = state<ConversationDetail>()
  const text = state(''),
    allowed = state(false),
    busy = state(false),
    error = state(''),
    initialized = state(false)
  const selection = state([...props.images]),
    scroller = state<HTMLElement>()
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
  const active = derive(
    () => detail.value?.turns.some((t) => ['queued', 'running'].includes(t.state)) ?? false,
  )
  const historyOpen = state(true)
  const historyOptions = derive(() =>
    conversations.value.map((c) => ({ label: c.title, value: c.id })),
  )
  const pinned = state(true)
  const streamState = state<'idle' | 'connected' | 'reconnecting'>('idle')
  let events: EventSource | undefined
  const currentTitle = derive(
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
    await afterPaint()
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
      props.onThread?.(id)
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
    props.onThread?.(result.id)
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
      await afterPaint()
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
  afterMount(async () => {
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
      if (current.value) props.onThread?.(current.value)
    })
    initialized.value = true
    if (!closed) timer = setTimeout(poll, 3000)
  })
  observe(
    () => props.images,
    (value) => {
      selection.value = [...value]
    },
  )
  observe(
    () => props.initialThread,
    (value) => {
      if (initialized.value && value && value !== current.value) void choose(value)
    },
  )
  observe(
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
  observe(
    () => props.full,
    () => {
      void followOutput()
    },
  )
  onDispose(() => {
    closed = true
    controller.abort()
    clearTimeout(timer)
    disconnect()
  })
  const bindings = {
    historyOpen,
    busy,
    conversations,
    current,
    historyOptions,
    currentTitle,
    active,
    streamState,
    error,
    scroller,
    detail,
    text,
    allowed,
    pinned,
    selection,
  }
  return () => {
    const historyOpen = bindings.historyOpen.value
    const busy = bindings.busy.value
    const conversations = bindings.conversations.value
    const current = bindings.current.value
    const historyOptions = bindings.historyOptions.value
    const currentTitle = bindings.currentTitle.value
    const active = bindings.active.value
    const streamState = bindings.streamState.value
    const error = bindings.error.value

    const detail = bindings.detail.value
    const text = bindings.text.value

    const allowed = bindings.allowed.value
    const pinned = bindings.pinned.value
    const selection = bindings.selection.value
    const { full, contextProjectId, contextProjectName } = props
    return (
      <>
        <Flex wrap gap="small" align="start" component="section" aria-label="全局 AI 助手">
          <div
            inert={!full || !historyOpen}
            aria-hidden={!full || !historyOpen}
            style={{
              display: full && historyOpen ? undefined : 'none',
              flex: '0 1 210px',
              maxWidth: '100%',
            }}
          >
            <>
              <Flex
                vertical
                gap="middle"
                style={Object.assign({}, full && historyOpen ? {} : { display: 'none' })}
              >
                <Flex align="center" justify="space-between" wrap gap="middle">
                  <span>{'对话'}</span>
                  <ActionButton
                    text
                    aria-label="收起对话历史"
                    onClick={() => {
                      bindings.historyOpen.value = false
                    }}
                  >
                    <PanelLeftClose size={17} />
                  </ActionButton>
                </Flex>
                <ActionButton
                  disabled={busy}
                  onClick={() => {
                    work(async () => {
                      await newConversation()
                      await loadDetail()
                    })
                  }}
                >
                  <Plus size={16} />
                  {'新对话'}
                </ActionButton>
                <div>{'最近对话'}</div>
                <nav aria-label="对话历史">
                  {(conversations ?? []).map((conversation) => (
                    <Button
                      key={conversation.id}
                      htmlType="button"
                      aria-current={current === conversation.id ? 'page' : undefined}
                      disabled={busy}
                      title={conversation.title}
                      onClick={() => {
                        choose(conversation.id)
                      }}
                    >
                      <MessageSquare size={15} />
                      <span>{conversation.title}</span>
                    </Button>
                  ))}
                  {!conversations.length ? <p>{' 开始一次对话，记录会保存在这里。 '}</p> : null}
                </nav>
                <div>
                  <span>{'iVistek AI'}</span>
                  <p>
                    {'从项目数据出发'}
                    <br />
                    {'协助完成模型开发'}
                  </p>
                  <RouteLink to="/system/settings">
                    <Settings2 size={14} />
                    {'模型与服务设置'}
                  </RouteLink>
                </div>
              </Flex>
            </>
          </div>
          <Flex vertical gap="middle" style={{ flex: '1 1 min(320px, 100%)', minWidth: 0 }}>
            {!full ? (
              <div>
                <span>
                  <MessageSquare size={16} />
                  {'AI 助手'}
                </span>
                <div>{props.windowControls}</div>
              </div>
            ) : null}
            <Flex align="center" justify="space-between" wrap gap="middle">
              {!full ? (
                <>
                  <SelectInput
                    aria-label="选择历史对话"
                    value={current || null}
                    options={historyOptions}
                    placeholder="选择历史对话"
                    disabled={busy}
                    onUpdateValue={(id) => {
                      if (id) void choose(id)
                    }}
                  />
                  <ActionButton
                    disabled={busy}
                    size="small"
                    onClick={() => {
                      work(async () => {
                        await newConversation()
                        await loadDetail()
                      })
                    }}
                  >
                    <Plus size={14} />
                    {'新对话'}
                  </ActionButton>
                </>
              ) : (
                <div>
                  {!historyOpen ? (
                    <ActionButton
                      text
                      aria-label="展开对话历史"
                      onClick={() => {
                        bindings.historyOpen.value = true
                      }}
                    >
                      <PanelLeftOpen size={17} />
                    </ActionButton>
                  ) : null}
                  <strong>{currentTitle}</strong>
                </div>
              )}
              {full ? (
                <span role="status">
                  <i />
                  {active
                    ? streamState === 'reconnecting'
                      ? '正在恢复连接'
                      : '正在处理'
                    : '全局工作台'}
                </span>
              ) : null}
              {full ? <div>{props.windowControls}</div> : null}
            </Flex>
            {error ? (
              <AlertBox type="error" showIcon={false}>
                {error}
                <RouteLink to="/system/settings">{'AI 服务设置'}</RouteLink>
              </AlertBox>
            ) : null}
            <div
              style={{ overflowY: 'auto', maxHeight: '55vh', minHeight: 0 }}
              ref={bindings.scroller.bind}
              onScroll={trackScroll}
            >
              <Flex vertical gap="middle">
                {!detail?.turns.length ? (
                  <div>
                    <div>
                      <MessageSquare size={26} />
                    </div>
                    <span>{'iVistek Studio · AI 助手'}</span>
                    <Typography.Title level={4} style={{ marginBlock: 0 }}>
                      {'今天想完成什么？'}
                    </Typography.Title>
                    <p>{'查询项目、分析模型，或者一起准备下一次训练。'}</p>
                    <BusinessGrid>
                      {(examples ?? []).map((example) => (
                        <Button
                          style={{
                            height: 'auto',
                            whiteSpace: 'normal',
                            padding: 12,
                            flexWrap: 'wrap',
                          }}
                          key={example.text}
                          htmlType="button"
                          aria-label={example.text}
                          disabled={busy}
                          onClick={() => {
                            bindings.text.value = example.text
                          }}
                        >
                          <DynamicIcon icon={example.icon} size={20} />
                          <strong>{example.title}</strong>
                          <span>{example.description}</span>
                        </Button>
                      ))}
                    </BusinessGrid>
                    <div>{'任务执行前会列出目标项目和参数，由你确认。'}</div>
                  </div>
                ) : null}
                {(detail?.turns ?? []).map((turn) => (
                  <article key={turn.id}>
                    <div>
                      <div>
                        {turn.input.message}
                        {turn.input.selected_images.length ? (
                          <Typography.Text type="secondary">
                            {'附带 '}
                            {turn.input.selected_images.length}
                            {' 张选中图片'}
                          </Typography.Text>
                        ) : null}
                      </div>
                    </div>
                    <div>
                      <div>
                        <span>
                          <MessageSquare size={15} />
                        </span>
                        <strong>{'iVistek'}</strong>
                        {['queued', 'running'].includes(turn.state) ? (
                          <span>{turn.state === 'queued' ? '等待处理' : '正在生成'}</span>
                        ) : turn.state !== 'succeeded' ? (
                          <span>{states[turn.state] || turn.state}</span>
                        ) : null}
                      </div>
                      <div>
                        {turn.answer ? <MarkdownMessage text={turn.answer} /> : null}
                        {['queued', 'running'].includes(turn.state) ? (
                          <div>
                            <span />
                            <span>
                              {turn.answer
                                ? '正在继续生成…'
                                : turn.trace.length
                                  ? '正在整理查询结果…'
                                  : '正在理解请求并查询资料…'}
                            </span>
                          </div>
                        ) : null}
                        {turn.error ? (
                          <AlertBox type="warning" showIcon={false}>
                            {turn.error}
                            {turn.answer && turn.state !== 'succeeded' ? (
                              <span>{' 上方为未完成回复，请勿视为最终结论。'}</span>
                            ) : null}
                          </AlertBox>
                        ) : null}
                        {['failed', 'interrupted'].includes(turn.state) &&
                        detail?.turns.at(-1)?.id === turn.id ? (
                          <ActionButton
                            size="small"
                            disabled={busy || active || !allowed}
                            title="使用原消息和原项目、图片范围再次请求 AI 服务，可能计费"
                            onClick={() => {
                              retry(turn)
                            }}
                          >
                            {'重试此消息'}
                          </ActionButton>
                        ) : null}
                        {turn.trace.length || turn.usage.prompt_tokens !== undefined ? (
                          <Disclosure
                            label={
                              <>
                                {'操作记录 · '}
                                {turn.trace.length}
                                {' 项'}
                              </>
                            }
                          >
                            {(turn.trace ?? []).map((step, i) => (
                              <p key={i}>
                                {step.title}
                                {' · '}
                                {step.state === 'read'
                                  ? '已查询'
                                  : step.state === 'failed'
                                    ? '未完成'
                                    : '等待确认'}
                                {step.error ? (
                                  <span>
                                    {'：'}
                                    {step.error}
                                  </span>
                                ) : null}
                              </p>
                            ))}
                            {turn.usage.prompt_tokens !== undefined ? (
                              <Typography.Text type="secondary">
                                {'输入 '}
                                {turn.usage.prompt_tokens}
                                {' / 输出 '}
                                {turn.usage.completion_tokens ?? '未知'}
                                {' Token'}
                              </Typography.Text>
                            ) : null}
                          </Disclosure>
                        ) : null}
                        {(detail?.actions.filter((a) => a.turn_id === turn.id) ?? []).map(
                          (action) => (
                            <ActionCard
                              key={action.id}
                              action={action}
                              busy={busy}
                              onDecide={decide}
                              onCancel={cancel}
                            />
                          ),
                        )}
                      </div>
                    </div>
                  </article>
                ))}
              </Flex>
            </div>
            <div>
              {!pinned ? (
                <ActionButton
                  size="small"
                  round
                  onClick={() => {
                    followOutput(true)
                  }}
                >
                  <ChevronDown size={14} />
                  {'回到最新回复'}
                </ActionButton>
              ) : null}
              <div>
                {contextProjectId || selection.length ? (
                  <div>
                    {contextProjectId ? (
                      <div>
                        <FolderOpen size={14} />
                        <span title={contextProjectName || contextProjectId}>
                          {contextProjectName || contextProjectId}
                        </span>
                        <ActionButton
                          text
                          size="tiny"
                          disabled={busy}
                          onClick={() => {
                            props.onClearContext?.()
                          }}
                        >
                          {'清除项目上下文'}
                        </ActionButton>
                      </div>
                    ) : null}
                    {selection.length ? (
                      <div>
                        <span>
                          {'本次附带 '}
                          {selection.length}
                          {' 张选中图片'}
                        </span>
                        <ActionButton
                          text
                          size="tiny"
                          disabled={busy}
                          onClick={() => {
                            bindings.selection.value = []
                          }}
                        >
                          {'清除范围'}
                        </ActionButton>
                      </div>
                    ) : null}
                  </div>
                ) : null}
                <div>
                  <TextInput
                    value={text}
                    onUpdateValue={(value) => {
                      bindings.text.value = value
                    }}
                    multiline
                    placeholder="描述你希望完成的操作，Ctrl+Enter 发送"
                    maxLength={4000}
                    autosize={{ minRows: 2, maxRows: 5 }}
                    disabled={busy}
                    onKeyDown={(event) => {
                      if (!event.ctrlKey || event.key !== 'Enter') return
                      event.preventDefault()
                      send()
                    }}
                  />
                  <div
                    style={{
                      display: 'flex',
                      gap: 8,
                      flexWrap: 'wrap',
                      justifyContent: 'space-between',
                    }}
                  >
                    <span>
                      {'Markdown 输出'}
                      <span>{'Ctrl + Enter 发送'}</span>
                    </span>
                    {active ? (
                      <ActionButton round disabled={busy} onClick={stop}>
                        <Square size={13} />
                        {'停止本轮'}
                      </ActionButton>
                    ) : (
                      <ActionButton
                        type="primary"
                        round
                        aria-label="发送"
                        disabled={busy || !allowed || !text.trim()}
                        loading={busy}
                        onClick={send}
                      >
                        <ArrowUp size={16} />
                        {'发送'}
                      </ActionButton>
                    )}
                  </div>
                </div>
                <div>
                  <CheckInput
                    checked={allowed}
                    onUpdateChecked={(value) => {
                      bindings.allowed.value = value
                    }}
                    disabled={busy}
                  >
                    {'允许将本次对话及必要的项目文字资料发送至所配置的 AI 服务'}
                  </CheckInput>
                  <span>{'执行须确认 · 标注须审核'}</span>
                </div>
              </div>
            </div>
          </Flex>
        </Flex>
      </>
    )
  }
})
