import { Disclosure } from '../../components/Disclosure'
import { Typography, Flex, Button, Card, Space, Statistic } from 'antd'
import { RefreshCw } from 'lucide-react'
import AppDialog from '../../components/AppDialog'
import { ActionButton, AlertBox, CheckInput } from '../../components/controls'
import { message, request } from '../../lib/http'
import {
  activeRoute,
  beforeLeave,
  beforeUpdate,
  navigationService,
  RouteLink,
} from '../../lib/navigation'
import { afterMount, derive, observe, onDispose, state, view } from '../../lib/viewModel'
import {
  bytes,
  canClean,
  identity,
  resourceNames,
  type StorageOverview,
  type StorageResource,
  useTrainingCleanup,
} from './useTrainingCleanup'

type Props = {} & {}
export default view<Props>(() => {
  const data = state<StorageOverview>()
  const route = activeRoute(),
    router = navigationService()
  const taskFilter = derive(() => (typeof route.query.task === 'string' ? route.query.task : ''))
  let loadController: AbortController | undefined
  const page = state(1),
    loading = state(false),
    error = state(''),
    onlyCleanable = state(false),
    selected = state<string[]>([])
  const {
    batch,
    open: confirming,
    checking,
    running,
    stopRequested,
    error: cleanupError,
    persistenceError,
    outstanding,
    unresolved,
    estimate,
    summary,
    choose,
    check,
    run,
    close,
  } = useTrainingCleanup(load)
  const locked = derive(
    () => loading.value || checking.value || running.value || confirming.value || unresolved.value,
  )
  const resources = derive(() => [
    ...new Map((data.value?.items ?? []).map((item) => [identity(item), item])).values(),
  ])
  const cleanable = derive(() => resources.value.filter(canClean))
  const shared = derive(() =>
    resources.value.filter((item) => ['package', 'blob'].includes(item.kind)),
  )
  const visibleShared = derive(() =>
    shared.value.filter((item) => !onlyCleanable.value || canClean(item)),
  )
  const tasks = derive(
    () =>
      data.value?.tasks ?? [
        ...new Map(
          resources.value.flatMap((item) => item.tasks).map((task) => [task.id, task]),
        ).values(),
      ],
  )
  const groups = derive(() =>
    tasks.value
      .map((task) => {
        const items = resources.value.filter(
          (item) =>
            !['package', 'blob'].includes(item.kind) &&
            item.tasks.some((linked) => linked.id === task.id),
        )
        return {
          task,
          items,
          cleanable: items.filter(canClean),
          cache: items.filter((item) => item.kind === 'dataset'),
          retained: items.filter((item) => ['outputs', 'records'].includes(item.kind)),
        }
      })
      .filter((group) => !onlyCleanable.value || group.cleanable.length),
  )
  const selectedItems = derive(() =>
    cleanable.value.filter((item) => selected.value.includes(identity(item))),
  )
  const allSelected = derive(
    () =>
      cleanable.value.length > 0 &&
      cleanable.value.every((item) => selected.value.includes(identity(item))),
  )
  const states: Record<string, string> = {
    succeeded: '已完成',
    failed: '失败',
    interrupted: '已中断',
    cancelled: '已取消',
    queued: '排队中',
    running: '训练中',
    cancelling: '取消中',
    preparing: '准备中',
    transferring: '传输中',
    collecting: '接收模型中',
    unknown: '未知',
  }
  const results: Record<string, string> = {
    completed: '已清理',
    partial: '部分清理',
    blocked: '已跳过',
    changed: '文件已变化',
    interrupted: '已中断',
  }
  function sum(items: StorageResource[]) {
    return items.reduce((total, item) => total + (item.bytes ?? 0), 0)
  }
  function amount(items: StorageResource[]) {
    return !items.length || items.every((item) => item.bytes === null)
      ? '未知'
      : `${bytes(sum(items))}${items.some((item) => !item.complete || item.bytes === null) ? '（部分统计）' : ''}`
  }
  function toggle(items: StorageResource[], checked: boolean) {
    const ids = items.filter(canClean).map(identity)
    selected.value = checked
      ? [...new Set([...selected.value, ...ids])]
      : selected.value.filter((id) => !ids.includes(id))
  }
  function filter(value: boolean) {
    onlyCleanable.value = value
    selected.value = []
  }
  async function load() {
    loadController?.abort()
    const active = new AbortController()
    loadController = active
    loading.value = true
    error.value = ''
    selected.value = []
    try {
      const query = taskFilter.value
        ? `task=${encodeURIComponent(taskFilter.value)}`
        : `page=${page.value}`
      const result = await request<StorageOverview>(`/storage/training?${query}`, {
        timeoutMs: 20000,
        signal: active.signal,
      })
      if (active.signal.aborted) return
      data.value = result
      return result
    } catch (cause) {
      if (active.signal.aborted) return
      data.value = undefined
      error.value = message(cause)
    } finally {
      if (!active.signal.aborted) loading.value = false
    }
  }
  async function navigate(delta: number) {
    if (locked.value) return
    page.value += delta
    await load()
  }
  function beforeUnload(event: BeforeUnloadEvent) {
    if (running.value) {
      event.preventDefault()
      event.returnValue = ''
    }
  }
  beforeLeave(() => !running.value && !checking.value)
  beforeUpdate(() => !running.value && !checking.value && !confirming.value)
  observe(taskFilter, () => {
    page.value = 1
    data.value = undefined
    void load()
  })
  afterMount(() => {
    void load()
    window.addEventListener('beforeunload', beforeUnload)
  })
  onDispose(() => {
    loadController?.abort()
    window.removeEventListener('beforeunload', beforeUnload)
  })
  const bindings = {
    locked,
    loading,
    error,
    persistenceError,
    taskFilter,
    data,
    tasks,
    batch,
    summary,
    unresolved,
    confirming,
    cleanable,
    shared,
    onlyCleanable,
    allSelected,
    selected,
    groups,
    visibleShared,
    selectedItems,
    page,
    checking,
    running,
    estimate,
    cleanupError,
    outstanding,
    stopRequested,
  }
  return () => {
    const locked = bindings.locked.value
    const loading = bindings.loading.value
    const error = bindings.error.value
    const persistenceError = bindings.persistenceError.value
    const taskFilter = bindings.taskFilter.value
    const data = bindings.data.value

    const batch = bindings.batch.value
    const summary = bindings.summary.value
    const unresolved = bindings.unresolved.value
    const confirming = bindings.confirming.value

    const cleanable = bindings.cleanable.value
    const shared = bindings.shared.value
    const onlyCleanable = bindings.onlyCleanable.value
    const allSelected = bindings.allSelected.value
    const selected = bindings.selected.value
    const groups = bindings.groups.value

    const visibleShared = bindings.visibleShared.value
    const selectedItems = bindings.selectedItems.value
    const page = bindings.page.value
    const checking = bindings.checking.value
    const running = bindings.running.value

    const estimate = bindings.estimate.value
    const cleanupError = bindings.cleanupError.value
    const outstanding = bindings.outstanding.value
    const stopRequested = bindings.stopRequested.value

    return (
      <>
        <Flex vertical component="section" gap={16}>
          <Flex component="header" align="center" justify="space-between" gap="small" wrap>
            <div>
              <Typography.Title level={4} style={{ marginBlock: 0 }}>
                {'训练缓存'}
              </Typography.Title>
              <p>{'按任务查看占用，集中清理可再生成的数据。'}</p>
            </div>
            <ActionButton disabled={locked} loading={loading} onClick={load}>
              <RefreshCw size={16} />
              {'刷新训练存储'}
            </ActionButton>
          </Flex>
          {error ? <AlertBox type="error">{error}</AlertBox> : null}
          {persistenceError ? <AlertBox type="warning">{persistenceError}</AlertBox> : null}
          {taskFilter ? (
            <div aria-label="当前任务范围">
              <span>
                {'当前仅查看'}
                {data?.tasks?.[0] ? `「${data.tasks[0].name}」` : '指定训练任务'}
                {'的文件与关联共用数据包。'}
              </span>
              <ActionButton
                text
                disabled={locked}
                onClick={() => {
                  router.replace({ query: { ...route.query, task: undefined } })
                }}
              >
                {'查看全部训练任务'}
              </ActionButton>
            </div>
          ) : null}
          {batch?.started ? (
            <div role="status">
              <span>
                {summary}
                {unresolved ? ' · 仍有未确认或未执行项' : ''}
              </span>
              <ActionButton
                text
                onClick={() => {
                  bindings.confirming.value = true
                }}
              >
                {unresolved ? '继续上次清理' : '查看清理结果'}
              </ActionButton>
            </div>
          ) : null}
          {data ? (
            <>
              <Card size="small">
                <Flex align="center" wrap gap={32}>
                  <Flex vertical gap={2}>
                    <Statistic title="本页可清理" value={bytes(sum(cleanable))} />
                    <Typography.Text type="secondary">
                      {cleanable.length} 项缓存，已按资源去重
                    </Typography.Text>
                  </Flex>
                  <Flex vertical gap={2}>
                    <Statistic
                      title="本页关联共用数据包"
                      value={shared.length ? amount(shared) : '0 B'}
                    />
                    <Typography.Text type="secondary">
                      {shared.length} 项，只计算一次
                    </Typography.Text>
                  </Flex>
                  <Flex vertical gap={4} style={{ flex: '1 1 260px' }}>
                    <Typography.Text strong>模型与训练结果保留</Typography.Text>
                    <Typography.Text type="secondary">
                      清理后，下次训练会重新准备缓存。原始图片、数据集版本、模型、训练结果和日志均保留。
                    </Typography.Text>
                  </Flex>
                </Flex>
              </Card>
              {data.trainer_state !== 'available' ? (
                <AlertBox type="warning" showIcon={false}>
                  {'训练端暂不可访问或尚不支持资源清理，训练端占用未知；可查看平台缓存。'}
                </AlertBox>
              ) : null}
              <Flex align="center" justify="space-between" wrap gap="middle">
                <Space.Compact>
                  <Button
                    type={!onlyCleanable ? 'primary' : 'default'}
                    aria-pressed={!onlyCleanable}
                    disabled={locked}
                    onClick={() => {
                      filter(false)
                    }}
                  >
                    {' 全部资源'}
                  </Button>
                  <Button
                    type={onlyCleanable ? 'primary' : 'default'}
                    aria-pressed={onlyCleanable}
                    disabled={locked}
                    onClick={() => {
                      filter(true)
                    }}
                  >
                    {' 可清理资源 '}
                  </Button>
                </Space.Compact>
                <CheckInput
                  checked={allSelected}
                  indeterminate={selected.length > 0 && !allSelected}
                  disabled={locked || !cleanable.length}
                  aria-disabled={locked || !cleanable.length}
                  onUpdateChecked={(checked) => toggle(cleanable, checked)}
                >
                  {'选择本页全部可清理缓存'}
                </CheckInput>
              </Flex>
              <Card>
                <Flex component="section" vertical gap={12} aria-label="任务文件">
                  <Flex align="center" justify="space-between" wrap gap="middle">
                    <Typography.Title level={5} style={{ marginBlock: 0 }}>
                      {'任务文件'}
                    </Typography.Title>
                    <span>{'每个任务独立保存的图片副本与训练结果'}</span>
                  </Flex>
                  {!groups.length ? (
                    <p>{data.total ? '本页没有符合条件的任务文件' : '暂无训练任务'}</p>
                  ) : null}
                  {(groups ?? []).map((group) => (
                    <Flex
                      vertical
                      gap={8}
                      component="article"
                      key={group.task.id}
                      style={{
                        borderTop: '1px solid var(--ant-color-border-secondary)',
                        paddingTop: 12,
                      }}
                    >
                      <Flex align="center" wrap gap="middle">
                        <CheckInput
                          aria-label={`选择任务缓存 ${group.task.name}`}
                          checked={
                            group.cleanable.length > 0 &&
                            group.cleanable.every((item) => selected.includes(identity(item)))
                          }
                          disabled={locked || !group.cleanable.length}
                          aria-disabled={locked || !group.cleanable.length}
                          onUpdateChecked={(checked) => toggle(group.cleanable, checked)}
                        />
                        <Flex
                          vertical
                          gap={2}
                          style={{ flex: '2 1 220px', minWidth: 0, overflowWrap: 'anywhere' }}
                        >
                          {group.task.project_id ? (
                            <RouteLink
                              to={`/projects/${group.task.project_id}/training?task=${group.task.id}`}
                            >
                              {group.task.name}
                            </RouteLink>
                          ) : (
                            <strong>{group.task.name}</strong>
                          )}
                          <Typography.Text type="secondary">
                            {group.task.project_name ?? '其他平台任务'}
                            {' · '}
                            {states[group.task.state] ?? '未知'}
                          </Typography.Text>
                          {group.task.dataset_id && group.task.project_id ? (
                            <RouteLink
                              to={`/projects/${group.task.project_id}/datasets?version=${group.task.dataset_id}`}
                            >
                              {group.task.dataset_name}
                            </RouteLink>
                          ) : (
                            <Typography.Text type="secondary">
                              {group.task.dataset_name}
                            </Typography.Text>
                          )}
                        </Flex>
                        <Flex vertical gap={2} style={{ flex: '1 1 105px' }}>
                          <span>{'图片副本'}</span>
                          <strong>{amount(group.cache)}</strong>
                        </Flex>
                        <Flex vertical gap={2} style={{ flex: '1 1 105px' }}>
                          <span>{'模型、结果与日志'}</span>
                          <strong>{amount(group.retained)}</strong>
                          <Typography.Text type="secondary">{'保留'}</Typography.Text>
                        </Flex>
                        <Flex vertical gap={2} style={{ flex: '1 1 105px' }}>
                          <span>{'可释放'}</span>
                          <strong>{bytes(sum(group.cleanable))}</strong>
                        </Flex>
                        <ActionButton
                          aria-label={`清理任务缓存 ${group.task.name}`}
                          disabled={locked || !group.cleanable.length}
                          onClick={() => {
                            choose(group.cleanable)
                          }}
                        >
                          {'清理缓存'}
                        </ActionButton>
                      </Flex>
                      <Disclosure label={<>{'查看资源明细与保留原因'}</>}>
                        {!group.items.length ? (
                          <p>{'训练端未返回此任务的文件统计，占用未知。'}</p>
                        ) : null}
                        {(group.items ?? []).map((item) => (
                          <Flex key={identity(item)} wrap align="center" gap="small">
                            <span>{resourceNames[item.kind] ?? '其他资源'}</span>
                            <strong>{bytes(item.bytes)}</strong>
                            <p>{item.reason}</p>
                            {item.kind === 'dataset' ? (
                              <ActionButton
                                size="small"
                                aria-label={`清理${resourceNames[item.kind]} ${group.task.name}`}
                                disabled={locked || !canClean(item)}
                                onClick={() => {
                                  choose([item])
                                }}
                              >
                                {'清理'}
                              </ActionButton>
                            ) : (
                              <span>{'保留'}</span>
                            )}
                          </Flex>
                        ))}
                      </Disclosure>
                    </Flex>
                  ))}
                </Flex>
              </Card>
              <Card>
                <Flex component="section" vertical gap={12} aria-label="共用数据包">
                  <Flex align="center" justify="space-between" wrap gap="middle">
                    <Typography.Title level={5} style={{ marginBlock: 0 }}>
                      {'共用数据包'}
                    </Typography.Title>
                    <span>{'同一份资源只列一次，可能关联其他页的任务'}</span>
                  </Flex>
                  {!visibleShared.length ? <p>{'本页没有符合条件的共用数据包'}</p> : null}
                  {(visibleShared ?? []).map((item) => (
                    <Flex
                      component="article"
                      key={identity(item)}
                      wrap
                      align="center"
                      gap="middle"
                      style={{
                        borderTop: '1px solid var(--ant-color-border-secondary)',
                        paddingTop: 12,
                      }}
                    >
                      <CheckInput
                        aria-label={`选择${resourceNames[item.kind]} ${item.tasks[0]?.name ?? ''}`}
                        checked={selected.includes(identity(item))}
                        disabled={locked || !canClean(item)}
                        aria-disabled={locked || !canClean(item)}
                        onUpdateChecked={(checked) => toggle([item], checked)}
                      />
                      <Flex vertical gap={4} style={{ flex: '2 1 250px', minWidth: 0 }}>
                        <strong>{resourceNames[item.kind]}</strong>
                        <p>{item.reason}</p>
                        {item.tasks.length ? (
                          <Disclosure
                            label={
                              <>
                                {'查看关联任务（'}
                                {item.tasks.length}
                                {' 项登记）'}
                              </>
                            }
                          >
                            {(item.tasks ?? []).map((task) => (
                              <div key={task.id}>
                                {task.project_id ? (
                                  <RouteLink
                                    to={`/projects/${task.project_id}/training?task=${task.id}`}
                                  >
                                    {task.project_name}
                                    {' / '}
                                    {task.name}
                                  </RouteLink>
                                ) : (
                                  <span>{task.name}</span>
                                )}
                                <span>
                                  {' · '}
                                  {states[task.state] ?? '未知'}
                                </span>
                              </div>
                            ))}
                          </Disclosure>
                        ) : null}
                      </Flex>
                      <Flex vertical gap={4}>
                        <strong>{bytes(item.bytes)}</strong>
                        <Typography.Text type="secondary">
                          {canClean(item)
                            ? '可清理'
                            : item.bytes === 0
                              ? '已清理 / 无文件'
                              : '暂不可清理'}
                        </Typography.Text>
                      </Flex>
                      <ActionButton
                        aria-label={`清理${resourceNames[item.kind]} ${item.tasks[0]?.name ?? ''}`}
                        disabled={locked || !canClean(item)}
                        onClick={() => {
                          choose([item])
                        }}
                      >
                        {'清理'}
                      </ActionButton>
                    </Flex>
                  ))}
                </Flex>
              </Card>
              {selectedItems.length ? (
                <Flex
                  align="center"
                  justify="space-between"
                  wrap
                  gap="middle"
                  role="region"
                  aria-label="批量清理缓存"
                >
                  <span>
                    {'已选 '}
                    <strong>{selectedItems.length}</strong>
                    {' 项 · 预计释放 '}
                    <strong>{bytes(sum(selectedItems))}</strong>
                  </span>
                  <div>
                    <ActionButton
                      disabled={locked}
                      onClick={() => {
                        bindings.selected.value = []
                      }}
                    >
                      {'取消选择'}
                    </ActionButton>
                    <ActionButton
                      type="primary"
                      disabled={locked}
                      onClick={() => {
                        choose(selectedItems)
                      }}
                    >
                      {'清理所选缓存'}
                    </ActionButton>
                  </div>
                </Flex>
              ) : null}
              {data.total ? (
                <Flex justify="end" wrap align="center" gap="small">
                  <span>
                    {'共 '}
                    {data.total}
                    {' 个任务 · 第 '}
                    {page}
                    {' 页'}
                  </span>
                  <ActionButton
                    disabled={locked || page === 1}
                    onClick={() => {
                      navigate(-1)
                    }}
                  >
                    {'上一页'}
                  </ActionButton>
                  <ActionButton
                    disabled={locked || page * data.page_size >= data.total}
                    onClick={() => {
                      navigate(1)
                    }}
                  >
                    {'下一页'}
                  </ActionButton>
                </Flex>
              ) : null}
            </>
          ) : loading ? (
            <p>{'正在核对训练文件…'}</p>
          ) : null}
          <Disclosure label={<> {'统计与清理范围'} </>}>
            <p>
              {
                ' 每页检查 10 个训练任务。共用数据包在本页去重，可能出现在其他页，不应跨页相加。关联清单可能截断，执行时仍检查全部关联任务。正在使用、最近一小时使用过或无法完整统计的缓存会保留。 '
              }
            </p>
            <p>
              {
                ' 批量清理逐项执行，可停止后续项，已完成的清理不能撤销。进度保存在当前浏览器标签页，刷新后可查看并继续，不会自动开始清理。部分失败或文件变化的资源需刷新后重新选择确认。 '
              }
            </p>
          </Disclosure>
          {confirming ? (
            <AppDialog title="确认清理训练缓存" busy={running || checking} wide onClose={close}>
              <Flex vertical gap="middle">
                {checking ? <p>{'正在重新核对所选缓存的状态与大小…'}</p> : null}
                {batch ? (
                  <>
                    <Flex wrap gap="large">
                      <Statistic title="选中资源" value={batch.selected} suffix="项" />
                      <Statistic title="本次清理" value={batch.operations.length} suffix="项" />
                      <Statistic title="预计释放" value={bytes(estimate)} />
                    </Flex>
                    <p>
                      {
                        ' 原始图片、数据集版本、模型权重、训练结果和日志保留。清理后需要重新生成或传输缓存，执行前会再次核对占用及文件变化。 '
                      }
                    </p>
                    {batch.started ? <p>{summary}</p> : null}
                    <div>
                      {(batch.operations ?? []).map((op) => (
                        <Flex wrap gap="middle" justify="space-between" key={op.payload.request_id}>
                          <Flex vertical gap={2}>
                            <strong>{op.label}</strong>
                            <Typography.Text type="secondary">
                              {op.result?.reason ||
                                op.error ||
                                (op.state === 'running'
                                  ? '正在清理…'
                                  : op.state === 'unknown'
                                    ? '结果未确认，重试将沿用原请求'
                                    : '等待执行')}
                            </Typography.Text>
                          </Flex>
                          <Flex vertical gap={2}>
                            <span>
                              {op.result
                                ? results[op.result.state]
                                : op.state === 'running'
                                  ? '执行中'
                                  : op.state === 'unknown'
                                    ? '待确认'
                                    : '待执行'}
                            </span>
                            <Typography.Text type="secondary">
                              {op.result
                                ? `确认释放 ${bytes(op.result.released_bytes)}`
                                : bytes(op.estimate)}
                            </Typography.Text>
                          </Flex>
                        </Flex>
                      ))}
                    </div>
                    {batch.skipped.length ? (
                      <Disclosure
                        open
                        label={
                          <>
                            {batch.skipped.length}
                            {' 项本次跳过'}
                          </>
                        }
                      >
                        <ul>
                          {(batch.skipped ?? []).map((item) => (
                            <li key={item.label}>
                              {item.label}
                              {'：'}
                              {item.reason}
                            </li>
                          ))}
                        </ul>
                      </Disclosure>
                    ) : null}
                    {!batch.operations.length ? <p>{'所选缓存当前均不可清理。'}</p> : null}
                  </>
                ) : null}
                {cleanupError ? (
                  <AlertBox type="error" showIcon={false}>
                    {cleanupError}
                  </AlertBox>
                ) : null}
                {persistenceError ? (
                  <AlertBox type="warning" showIcon={false}>
                    {persistenceError}
                  </AlertBox>
                ) : null}
              </Flex>
              <Flex justify="end" wrap gap="small" style={{ marginBlockStart: 16 }}>
                <ActionButton disabled={running || checking} onClick={close}>
                  {batch?.started ? (outstanding.length ? '收起' : '完成') : '取消'}
                </ActionButton>
                {running ? (
                  <ActionButton
                    disabled={stopRequested}
                    onClick={() => {
                      bindings.stopRequested.value = true
                    }}
                  >
                    {stopRequested ? '将在当前项结束后停止' : '停止后续清理'}
                  </ActionButton>
                ) : !batch ? (
                  <ActionButton disabled={checking} onClick={check}>
                    {'重新检查'}
                  </ActionButton>
                ) : outstanding.length ? (
                  <ActionButton type="primary" disabled={checking} onClick={run}>
                    {batch.started ? '继续清理未确认项' : '确认清理缓存'}
                  </ActionButton>
                ) : null}
              </Flex>
            </AppDialog>
          ) : null}
        </Flex>
      </>
    )
  }
})
