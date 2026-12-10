import { RecordChoice } from '../../components/RecordChoice'
import { Disclosure } from '../../components/Disclosure'
import '../training/modelDevelopment.css'
import { Card, Flex, Typography } from 'antd'
import { Space, Statistic, Button, Tag } from 'antd'

import MeasuredProgress from '../../components/MeasuredProgress'
import { Layers, ListVideo, Plus, RefreshCw, RotateCcw, Square } from 'lucide-react'
import AppDialog from '../../components/AppDialog'
import PagePagination from '../../components/PagePagination'
import { ActionButton, AlertBox, useNotices } from '../../components/controls'
import { message, request } from '../../lib/http'
import { activeRoute, navigationService, RouteLink } from '../../lib/navigation'
import { afterMount, derive, observe, onDispose, state, view } from '../../lib/viewModel'
import { runsModels } from '../accounts/session'
import { dateLabel, type Page, type Project, projectPath } from '../projects/api'
import ModelVersions from './ModelVersions'
import TrainingCreateDialog from './TrainingCreateDialog'
import TrainingHistory from './TrainingHistory'
import TrainingLineage from './TrainingLineage'
import { metricLabels, type ModelVersion, stateLabels, terminal, type TrainingTask } from './api'

function taskStatus(task: TrainingTask) {
  return task.cancel_requested && !terminal.has(task.state)
    ? '正在取消'
    : (stateLabels[task.state] ?? task.state)
}

function TaskStatus({ task }: { task: TrainingTask }) {
  const label = taskStatus(task)
  const color =
    task.state === 'failed'
      ? 'error'
      : task.state === 'succeeded'
        ? 'success'
        : label === '正在取消' || task.state === 'interrupted'
          ? 'warning'
          : task.state === 'running'
            ? 'primary'
            : 'default'
  return <Tag color={color === 'primary' ? 'processing' : color}>{label}</Tag>
}

function TaskProgress({ task }: { task: TrainingTask }) {
  const rounds = `已完成 ${task.epoch} / ${task.options.epochs} 轮`
  if (terminal.has(task.state)) return <p>{rounds}</p>
  if (task.state === 'queued' && !task.cancel_requested) return <p>等待训练端开始执行</p>
  const running = task.state === 'running' && !task.cancel_requested && task.options.epochs > 0
  return (
    <Card size="small">
      <MeasuredProgress
        label={running ? '训练轮次进度' : taskStatus(task)}
        caption={running ? rounds : taskStatus(task)}
        total={running ? task.options.epochs : undefined}
        value={running ? task.epoch : undefined}
      />
      {running && task.epoch >= task.options.epochs && <p>轮次已完成，等待训练端返回结果。</p>}
    </Card>
  )
}

type Props = { project: Project } & {}
export default view<Props>((props) => {
  const route = activeRoute(),
    router = navigationService(),
    notices = useNotices()
  const tasks = state<TrainingTask[]>([]),
    models = state<ModelVersion[]>([]),
    selected = state<TrainingTask | null>(null)
  const page = state(1),
    pageSize = state(20),
    total = state(0),
    modelPage = state(1),
    modelPageSize = state(20),
    modelTotal = state(0),
    loading = state(false),
    error = state('')
  const creating = state(false),
    retry = state<TrainingTask | null>(null),
    cancelling = state(false),
    cancelDialog = state(false)
  const loaded = state(false)
  const showTasks = derive(
    () =>
      typeof route.query.task === 'string' ||
      route.query.view === 'tasks' ||
      (route.query.view !== 'models' && loaded.value && !modelTotal.value && total.value > 0),
  )
  const cancelError = state(''),
    datasetId = state('')
  const base = projectPath(props.project.id)
  const controller = new AbortController()
  let timer: ReturnType<typeof setTimeout> | undefined
  const backgroundLoad = state(false)
  let detailSequence = 0
  const metrics = derive(() =>
    Object.entries(selected.value?.metrics ?? {}).filter(([key]) => key in metricLabels),
  )
  async function select(task: TrainingTask | string) {
    const sequence = ++detailSequence
    const id = typeof task === 'string' ? task : task.id
    try {
      const value = await request<TrainingTask>(`${base}/training/${encodeURIComponent(id)}`, {
        signal: controller.signal,
      })
      if (sequence === detailSequence) selected.value = value
    } catch (cause) {
      if (!controller.signal.aborted && sequence === detailSequence) error.value = message(cause)
    }
  }
  async function load(quiet = false) {
    if (loading.value || controller.signal.aborted) return
    const sequence = detailSequence
    backgroundLoad.value = quiet
    loading.value = true
    error.value = ''
    try {
      const [taskPage, versions] = await Promise.all([
        request<Page<TrainingTask>>(
          `${base}/training?page=${page.value}&page_size=${pageSize.value}`,
          {
            signal: controller.signal,
          },
        ),
        request<Page<ModelVersion>>(
          `${base}/models?page=${modelPage.value}&page_size=${modelPageSize.value}`,
          {
            signal: controller.signal,
          },
        ),
      ])
      tasks.value = taskPage.items
      total.value = taskPage.total
      models.value = versions.items
      modelTotal.value = versions.total
      loaded.value = true
      const current =
        selected.value ?? (typeof route.query.task === 'string' ? route.query.task : tasks.value[0])
      if (showTasks.value && current && sequence === detailSequence) await select(current)
    } catch (cause) {
      if (!controller.signal.aborted) error.value = message(cause)
    } finally {
      loading.value = false
      if (!quiet) schedule()
    }
  }
  function schedule() {
    clearTimeout(timer)
    timer = setTimeout(async () => {
      if (!document.hidden) await load(true)
      if (!controller.signal.aborted) schedule()
    }, 3000)
  }
  function create(task: TrainingTask | null = null) {
    retry.value = task
    creating.value = true
  }
  function openNew() {
    datasetId.value = ''
    create()
  }
  function openCancel() {
    cancelError.value = ''
    cancelDialog.value = true
  }
  async function created(task: TrainingTask) {
    creating.value = false
    selected.value = task
    page.value = 1
    datasetId.value = ''
    notices.success('训练任务已创建')
    await router.replace({ query: { task: task.id } })
    await load()
  }
  async function changePage(value: number, kind: 'tasks' | 'models') {
    if (kind === 'tasks') page.value = value
    else modelPage.value = value
    await load()
  }
  async function cancel() {
    if (!selected.value || cancelling.value) return
    cancelling.value = true
    cancelError.value = ''
    try {
      selected.value = await request<TrainingTask>(`${base}/training/${selected.value.id}/cancel`, {
        method: 'POST',
        signal: controller.signal,
      })
      cancelDialog.value = false
      notices.info('取消请求已保存，等待训练端确认')
      await load()
    } catch (cause) {
      if (!controller.signal.aborted) cancelError.value = message(cause)
    } finally {
      cancelling.value = false
    }
  }
  afterMount(() => load())
  observe(
    () => route.query.dataset,
    (value) => {
      datasetId.value = typeof value === 'string' ? value : ''
      if (datasetId.value && !(props.project.archived || !runsModels(props.project))) create()
      else creating.value = false
    },
    { immediate: true },
  )
  function closeCreate() {
    creating.value = false
    if (route.query.dataset) void router.replace({ query: { ...route.query, dataset: undefined } })
  }
  function chooseTask(task: TrainingTask) {
    if (route.query.task === task.id) void select(task)
    else void router.push({ query: { task: task.id } })
  }
  observe([() => route.query.task, () => route.query.view], ([value]) => {
    ++detailSequence
    selected.value = null
    error.value = ''
    if (!showTasks.value) return
    if (typeof value === 'string') void select(value)
    else if (tasks.value[0]) void select(tasks.value[0])
  })
  onDispose(() => {
    controller.abort()
    clearTimeout(timer)
  })
  const bindings = {
    models,
    page,
    showTasks,
    loaded,
    modelTotal,
    tasks,
    total,
    loading,
    error,
    modelPage,
    modelPageSize,
    selected,
    pageSize,
    metrics,
    creating,
    datasetId,
    retry,
    cancelDialog,
    cancelling,
    cancelError,
  }
  return () => {
    const models = bindings.models.value
    const page = bindings.page.value
    const showTasks = bindings.showTasks.value
    const loaded = bindings.loaded.value
    const modelTotal = bindings.modelTotal.value
    const tasks = bindings.tasks.value
    const total = bindings.total.value
    const loading = bindings.loading.value
    const refreshing = loading && !backgroundLoad.value

    const error = bindings.error.value
    const modelPage = bindings.modelPage.value
    const modelPageSize = bindings.modelPageSize.value
    const selected = bindings.selected.value

    const pageSize = bindings.pageSize.value
    const metrics = bindings.metrics.value

    const creating = bindings.creating.value
    const datasetId = bindings.datasetId.value
    const retry = bindings.retry.value
    const cancelDialog = bindings.cancelDialog.value
    const cancelling = bindings.cancelling.value
    const cancelError = bindings.cancelError.value
    const { project } = props
    return (
      <>
        <Flex vertical gap="middle" className="model-development">
          <Flex align="center" justify="space-between" wrap gap="middle">
            <nav aria-label="训练与模型视图">
              <Space.Compact>
                <RouteLink to={{ query: { view: 'models' } }}>
                  {({ href, navigate }) => (
                    <Button
                      href={href}
                      onClick={navigate}
                      color={!showTasks ? 'primary' : 'default'}
                      variant={!showTasks ? 'filled' : 'outlined'}
                      aria-current={!showTasks ? 'page' : undefined}
                      aria-label="模型版本"
                    >
                      <Layers size={16} />
                      {'模型版本 '}
                      {loaded ? <span>{modelTotal}</span> : null}
                    </Button>
                  )}
                </RouteLink>
                <RouteLink to={{ query: { view: 'tasks' } }}>
                  {({ href, navigate }) => (
                    <Button
                      href={href}
                      onClick={navigate}
                      color={showTasks ? 'primary' : 'default'}
                      variant={showTasks ? 'filled' : 'outlined'}
                      aria-current={showTasks ? 'page' : undefined}
                      aria-label="训练任务"
                    >
                      <ListVideo size={16} />
                      {'训练任务 '}
                      {loaded ? <span>{total}</span> : null}
                    </Button>
                  )}
                </RouteLink>
              </Space.Compact>
            </nav>
            <Flex wrap gap="small" align="center">
              <ActionButton
                loading={refreshing}
                onClick={() => {
                  load()
                }}
              >
                <RefreshCw size={14} />
                {'刷新'}
              </ActionButton>
              <ActionButton
                type="primary"
                disabled={project.archived || !runsModels(project)}
                onClick={openNew}
              >
                <Plus size={15} />
                {'创建训练'}
              </ActionButton>
            </Flex>
          </Flex>
          {error ? (
            <AlertBox type="error" showIcon={false} role="alert">
              {error}
            </AlertBox>
          ) : null}
          {!loaded && !error ? <p role="status">{'正在加载模型与训练记录…'}</p> : null}
          {loaded && !showTasks ? (
            <section aria-label="模型版本">
              <ModelVersions
                models={models}
                project={project}
                firstPage={modelPage === 1}
                taskCount={total}
              />
              {modelTotal > modelPageSize || modelPage > 1 ? (
                <PagePagination
                  page={modelPage}
                  total={modelTotal}
                  pageSize={modelPageSize}
                  busy={loading}
                  onChange={(event) => {
                    changePage(event, 'models')
                  }}
                  onSizeChange={(event) => {
                    bindings.modelPageSize.value = event
                    changePage(1, 'models')
                  }}
                />
              ) : null}
            </section>
          ) : null}
          {loaded && showTasks ? (
            <Flex wrap gap={16} align="start" className="md-workspace">
              {!tasks.length ? (
                <Card size="small">
                  <Typography.Title level={5} style={{ marginBlock: 0 }}>
                    {'还没有训练任务'}
                  </Typography.Title>
                  <p>{'先完成标注并创建数据集版本，再开始第一轮训练。'}</p>
                  <RouteLink to={`/projects/${project.id}/datasets`}>{'查看数据集版本'}</RouteLink>
                </Card>
              ) : (
                <Card
                  size="small"
                  aria-label="训练任务列表"
                  title="任务列表"
                  extra={<Typography.Text type="secondary">{total} 项</Typography.Text>}
                >
                  <Flex className="md-records" vertical gap={4}>
                    {tasks.map((task) => (
                      <RecordChoice
                        key={task.id}
                        name={task.name}
                        selected={selected?.id === task.id}
                        label={'查看训练 ' + task.name}
                        meta={
                          <>
                            <TaskStatus task={task} />
                            <time dateTime={task.created_at}>{dateLabel(task.created_at)}</time>
                          </>
                        }
                        onClick={() => chooseTask(task)}
                      />
                    ))}
                  </Flex>
                  {(total > pageSize || page > 1) && (
                    <PagePagination
                      page={page}
                      total={total}
                      pageSize={pageSize}
                      busy={loading}
                      onChange={(event) => {
                        changePage(event, 'tasks')
                      }}
                      onSizeChange={(event) => {
                        bindings.pageSize.value = event
                        changePage(1, 'tasks')
                      }}
                    />
                  )}
                </Card>
              )}
              {selected ? (
                <Card
                  className="md-detail"
                  styles={{ body: { display: 'flex', flexDirection: 'column', gap: 16 } }}
                >
                  <Flex align="center" justify="space-between" wrap gap="middle">
                    <div>
                      <Flex wrap gap="small" align="center">
                        <Typography.Title level={4} style={{ marginBlock: 0 }}>
                          {selected.name}
                        </Typography.Title>
                        <TaskStatus task={selected} />
                      </Flex>
                      <Space wrap className="md-subtle" separator="·">
                        <span>{selected.options.preset || '项目模型版本'}</span>
                        <span>{selected.options.image_size} 像素</span>
                        <span>每批 {selected.options.batch} 张</span>
                        <span>
                          {selected.options.device === 'auto'
                            ? '自动选择设备'
                            : selected.options.device === 'cpu'
                              ? 'CPU'
                              : `GPU ${selected.options.device}`}
                        </span>
                      </Space>
                    </div>
                    <Flex wrap gap="small" align="center">
                      {!terminal.has(selected.state) ? (
                        <ActionButton
                          disabled={selected.cancel_requested || !runsModels(project)}
                          onClick={openCancel}
                        >
                          <Square size={14} />
                          {selected.cancel_requested ? '等待取消确认' : '取消训练'}
                        </ActionButton>
                      ) : (
                        <ActionButton
                          disabled={project.archived || !runsModels(project)}
                          onClick={() => {
                            create(selected)
                          }}
                        >
                          <RotateCcw size={14} />
                          {'重新创建训练'}
                        </ActionButton>
                      )}
                    </Flex>
                  </Flex>
                  {selected.error ? (
                    <AlertBox
                      type={selected.state === 'failed' ? 'error' : 'warning'}
                      title={selected.state === 'failed' ? '失败原因' : '任务提示'}
                    >
                      <p>{selected.error}</p>
                    </AlertBox>
                  ) : null}
                  <TaskProgress task={selected} />
                  {metrics.length ? (
                    <Flex component="section" vertical gap={10} aria-label="训练指标">
                      <Typography.Title level={5} style={{ marginBlock: 0 }}>
                        {selected.evidence?.final_evaluated
                          ? '最佳模型验证指标'
                          : selected.state === 'succeeded'
                            ? '训练结果指标'
                            : '最近轮次指标'}
                      </Typography.Title>
                      <Flex wrap gap={8} className="md-metrics">
                        {metrics.map(([key, value]) => (
                          <Statistic
                            key={key}
                            title={metricLabels[key]}
                            value={value * 100}
                            precision={1}
                            suffix="%"
                          />
                        ))}
                      </Flex>
                    </Flex>
                  ) : null}
                  <Flex vertical gap={20}>
                    <TrainingHistory task={selected} />
                    <Flex vertical gap={12}>
                      <TrainingLineage
                        key={selected.id}
                        projectId={project.id}
                        taskId={selected.id}
                        datasetId={selected.dataset_id}
                      />
                      <Disclosure label={<> {'训练日志'} </>}>
                        <pre>{selected.log_tail || '等待训练端输出日志…'}</pre>
                      </Disclosure>
                    </Flex>
                  </Flex>
                </Card>
              ) : null}
            </Flex>
          ) : null}
          {creating ? (
            <TrainingCreateDialog
              key={datasetId}
              projectId={project.id}
              datasetId={datasetId}
              retry={retry}
              onClose={closeCreate}
              onCreated={created}
            />
          ) : null}
          {cancelDialog ? (
            <AppDialog
              title="取消训练"
              busy={cancelling}
              onClose={() => {
                bindings.cancelDialog.value = false
              }}
            >
              <Flex vertical gap="middle">
                <p>
                  {'确认停止当前训练？任务记录和日志会保留；未完成的任务不会生成可用模型版本。'}
                </p>
                {cancelError ? (
                  <AlertBox type="error" showIcon={false} role="alert">
                    {cancelError}
                  </AlertBox>
                ) : null}
              </Flex>
              <Flex justify="end" wrap gap="small" style={{ marginBlockStart: 16 }}>
                <ActionButton
                  disabled={cancelling}
                  onClick={() => {
                    bindings.cancelDialog.value = false
                  }}
                >
                  {'继续训练'}
                </ActionButton>
                <ActionButton type="error" loading={cancelling} onClick={cancel}>
                  {'确认取消训练'}
                </ActionButton>
              </Flex>
            </AppDialog>
          ) : null}
        </Flex>
      </>
    )
  }
})
