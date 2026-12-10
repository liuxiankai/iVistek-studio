import { Images, RefreshCw, Settings2 } from 'lucide-react'
import AIJobResults from './AIJobResults'
import {
  Button,
  Card,
  Col,
  Divider,
  Empty,
  Flex,
  Row,
  Skeleton,
  Space,
  Tag,
  Typography,
} from 'antd'
import AppDialog from '../../components/AppDialog'
import {
  ActionButton,
  AlertBox,
  CheckInput,
  FormField,
  SelectInput,
} from '../../components/controls'
import { message, request } from '../../lib/http'
import { beforeLeave, beforeUpdate, RouteLink } from '../../lib/navigation'
import { afterMount, derive, observe, onDispose, state, view } from '../../lib/viewModel'
import AnnotationCanvas from '../annotations/AnnotationCanvas'
import { type AnnotationDocument, annotationPath, type Box } from '../annotations/api'
import { type Category, categoryLabel, imageUrl, projectPath } from '../projects/api'
import { type AIItem, type AIJob, type AISettings, aiStates, type JobSummary } from './api'

type Props = {
  projectId: string
  imageIds: string[]
  currentOnly?: boolean
  readonly?: boolean
  embedded?: boolean
  initialJob?: string
} & {
  onClose?: (...args: []) => void
  onSaved?: (...args: []) => void
  onSelectedJob?: (...args: [job: string]) => void
}
export default view<Props>((props) => {
  const path = `${projectPath(props.projectId)}/ai`
  const settings = state<AISettings>(),
    categories = state<Category[]>([]),
    selectedCategories = state<string[]>([])
  const initializing = state(true)
  const allowed = state(false),
    busy = state(false),
    error = state(''),
    jobs = state<JobSummary[]>([]),
    job = state<AIJob>()
  const activeJob = state(props.initialJob || ''),
    review = state<AIItem>(),
    document = state<AnnotationDocument>(),
    boxes = state<Box[]>([]),
    selected = state('')
  const requestId = state(crypto.randomUUID()),
    reviewMutation = state(crypto.randomUUID())
  const controller = new AbortController()
  const init = { signal: controller.signal }
  let timer: ReturnType<typeof setTimeout> | undefined
  let closed = false
  let refreshSequence = 0
  const categoryOptions = derive(() =>
    categories.value.map((c) => ({ label: categoryLabel(c), value: c.id })),
  )
  const selectedBox = derive(() => boxes.value.find((b) => b.id === selected.value))
  observe([selectedCategories, () => settings.value?.revision], () => {
    requestId.value = crypto.randomUUID()
  })
  observe(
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
      props.onSelectedJob?.(id)
    } else job.value = undefined
  }
  observe(
    () => props.initialJob,
    (id) => {
      if (!props.embedded || (id || '') === activeJob.value) return
      activeJob.value = id || ''
      job.value = undefined
      review.value = undefined
      void act(refresh)
    },
  )
  function canLeave() {
    return (
      !props.embedded ||
      (!busy.value &&
        (!review.value || window.confirm('正在审核候选，离开会放弃本次尚未确认的修改。是否离开？')))
    )
  }
  beforeLeave(canLeave)
  beforeUpdate((to, from) => {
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
      props.onSaved?.()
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
  afterMount(async () => {
    await load()
    initializing.value = false
    if (!closed) timer = setTimeout(poll, 3000)
  })
  onDispose(() => {
    closed = true
    controller.abort()
    clearTimeout(timer)
  })
  const bindings = {
    busy,
    job,
    error,
    review,
    document,
    boxes,
    categories,
    selected,
    selectedBox,
    categoryOptions,
    settings,
    allowed,
    selectedCategories,
    activeJob,
    jobs,
  }
  return () => {
    const busy = bindings.busy.value
    const job = bindings.job.value
    const error = bindings.error.value
    const review = bindings.review.value
    const document = bindings.document.value

    const boxes = bindings.boxes.value
    const categories = bindings.categories.value
    const selected = bindings.selected.value
    const selectedBox = bindings.selectedBox.value
    const categoryOptions = bindings.categoryOptions.value
    const settings = bindings.settings.value
    const allowed = bindings.allowed.value
    const selectedCategories = bindings.selectedCategories.value
    const activeJob = bindings.activeJob.value

    const jobs = bindings.jobs.value

    const { embedded, projectId, readonly, imageIds } = props
    const Container = embedded ? 'section' : AppDialog
    const service = (
      <Card
        title="标注服务"
        extra={
          settings && (
            <Tag color={settings.enabled ? 'processing' : 'default'}>
              {settings.enabled ? '已启用' : '未启用'}
            </Tag>
          )
        }
      >
        {settings ? (
          <Flex vertical gap={16}>
            <Flex vertical gap={4}>
              <Typography.Text type="secondary">当前模型</Typography.Text>
              <Typography.Text strong>{settings.model || '尚未配置'}</Typography.Text>
              <Typography.Text type="secondary" style={{ overflowWrap: 'anywhere' }}>
                {settings.base_url || '请先配置 AI 服务地址。'}
              </Typography.Text>
              <RouteLink to="/system/settings">
                <Space size={4}>
                  <Settings2 size={14} />
                  配置 AI 服务
                </Space>
              </RouteLink>
            </Flex>
            {!settings.enabled && (
              <AlertBox type="info">AI 服务尚未启用。可先在类别与样例中准备参考资料。</AlertBox>
            )}
            <Divider style={{ margin: 0 }} />
            <Flex vertical gap={8}>
              <Typography.Text strong>项目授权</Typography.Text>
              <CheckInput checked={allowed} disabled={busy || readonly} onUpdateChecked={setPolicy}>
                允许向当前 AI 服务发送待标注图片、类别说明和参考样例
              </CheckInput>
              <Typography.Text type="secondary">
                撤销授权会取消未完成的任务。已发送的请求无法撤回。
              </Typography.Text>
            </Flex>
            {imageIds.length ? (
              <>
                <FormField label="本次识别类别（每类需至少一张正向样例）">
                  <SelectInput
                    value={selectedCategories}
                    onUpdateValue={(value) => {
                      bindings.selectedCategories.value = value
                    }}
                    multiple
                    options={categoryOptions}
                    disabled={busy || readonly}
                  />
                </FormField>
                <ActionButton
                  type="primary"
                  disabled={
                    busy ||
                    readonly ||
                    !allowed ||
                    !settings.enabled ||
                    !selectedCategories.length ||
                    selectedCategories.length > 20 ||
                    imageIds.length > 50
                  }
                  loading={busy}
                  onClick={create}
                >
                  {'为所选 '}
                  {imageIds.length}
                  {' 张图片生成候选'}
                </ActionButton>
                <Typography.Text type="secondary">
                  单次最多 50 张图片、20 个类别和 40
                  张参考图。关闭窗口后继续处理，候选需审核后才会写入标注。
                </Typography.Text>
              </>
            ) : null}
          </Flex>
        ) : initializing.value ? (
          <Skeleton active paragraph={{ rows: 2 }} />
        ) : (
          <Button onClick={() => act(load)} disabled={busy}>
            重新加载服务配置
          </Button>
        )}
      </Card>
    )
    const history = (
      <Card
        style={embedded ? { height: '100%', display: 'flex', flexDirection: 'column' } : undefined}
        styles={{
          body: {
            flex: 1,
            display: 'flex',
            flexDirection: 'column',
            justifyContent: !job && !jobs.length ? 'center' : undefined,
          },
        }}
        title="最近任务"
        extra={
          <Space wrap>
            <Button icon={<RefreshCw size={14} />} disabled={busy} onClick={() => act(refresh)}>
              刷新
            </Button>
            {embedded && !readonly && (
              <RouteLink to={`/projects/${projectId}/images`}>
                {({ href, navigate }) => (
                  <Button icon={<Images size={14} />} type="primary" href={href} onClick={navigate}>
                    选择图片创建任务
                  </Button>
                )}
              </RouteLink>
            )}
          </Space>
        }
      >
        <Flex vertical gap={16}>
          {(jobs.length > 0 || job) && (
            <SelectInput
              aria-label="选择 AI 任务"
              value={activeJob}
              onUpdateValue={(value) => {
                bindings.activeJob.value = value
                act(refresh)
              }}
              disabled={busy}
              options={jobs.map((j) => ({
                label: `${new Date(j.created_at).toLocaleString()} · ${j.completed}/${j.total} · ${aiStates[j.state] || j.state}`,
                value: j.id,
              }))}
              placeholder="选择任务"
            />
          )}
          {job ? (
            <AIJobResults
              projectId={projectId}
              job={job}
              busy={busy}
              readonly={readonly}
              onReview={openReview}
              onCancel={() =>
                act(async () => {
                  await request(`${path}/jobs/${job.id}/cancel`, { ...init, method: 'POST' })
                  await refresh()
                })
              }
              onRetry={(item) =>
                act(async () => {
                  await request(`${path}/jobs/${job.id}/items/${item.id}/retry`, {
                    ...init,
                    method: 'POST',
                  })
                  await refresh()
                })
              }
            />
          ) : initializing.value || (jobs.length > 0 && !error) ? (
            <Skeleton active />
          ) : (
            !error && (
              <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无 AI 任务">
                <Typography.Text type="secondary">
                  {embedded
                    ? '先在「类别与样例」准备参考图，再选择图片创建任务。'
                    : '生成的候选标注将在这里等待审核。'}
                </Typography.Text>
              </Empty>
            )
          )}
        </Flex>
      </Card>
    )
    return (
      <>
        <Container
          title="AI 样例辅助标注"
          {...(embedded ? {} : { wide: true, busy })}
          onClose={() => {
            props.onClose?.()
          }}
        >
          <Flex vertical gap={16}>
            {error ? (
              <AlertBox type="error" showIcon={false} role="alert">
                {error}
              </AlertBox>
            ) : null}
            {review && document ? (
              <>
                {job?.stale_categories?.length ? (
                  <AlertBox type="warning" showIcon={false}>
                    {'以下类别或参考资料在生成后已变化，请重新核对：'}
                    {job.stale_categories.join('、')}
                  </AlertBox>
                ) : null}
                <Flex align="center" wrap justify="space-between" gap={12}>
                  <div>
                    <Typography.Text strong>{review.filename}</Typography.Text>
                    <p>
                      {'灰框为已有标注；彩色虚线为待审核候选。可拖动、缩放、改类别或删除候选。'}
                    </p>
                  </div>
                  <ActionButton
                    disabled={busy}
                    onClick={() => {
                      bindings.review.value = undefined
                    }}
                  >
                    {'返回任务'}
                  </ActionButton>
                </Flex>
                {review.revision !== document.revision ? (
                  <AlertBox type="warning" showIcon={false}>
                    {'生成后正式标注已变化。以下已载入最新标注，请重新对照后决定是否采纳。'}
                  </AlertBox>
                ) : null}
                {review.result.outcome !== 'candidates' ? (
                  <AlertBox type="info" showIcon={false}>
                    {review.result.outcome === 'uncertain'
                      ? 'AI 无法确定，请人工检查。'
                      : '未生成候选框，不代表图片无目标。'}
                  </AlertBox>
                ) : null}
                {review.result.note ? (
                  <p>
                    {'AI 说明：'}
                    {review.result.note}
                  </p>
                ) : null}
                <Row gutter={[16, 16]}>
                  <Col xs={24} lg={17}>
                    <Card size="small">
                      <AnnotationCanvas
                        key={review.id}
                        src={imageUrl(projectId, review.image_id, 'original')}
                        width={review.width}
                        height={review.height}
                        boxes={boxes}
                        contextBoxes={document.objects}
                        candidateStyle={true}
                        allowDraw={false}
                        categories={categories}
                        category={''}
                        selected={selected}
                        readonly={busy || readonly === true}
                        onChange={changeBoxes}
                        onSelect={(event) => {
                          bindings.selected.value = event
                        }}
                        onCategory={changeCategory}
                      />
                    </Card>
                  </Col>
                  <Col xs={24} lg={7}>
                    <Card size="small" title="候选审核">
                      <Flex vertical gap={10}>
                        <strong>
                          {'待采纳 '}
                          {boxes.length}
                          {' 个'}
                        </strong>
                        <p>{'修改后需点击下方确认，才会保存为正式标注。'}</p>
                        {selectedBox ? (
                          <SelectInput
                            value={selectedBox.category_id}
                            options={categoryOptions}
                            disabled={busy}
                            onUpdateValue={changeCategory}
                          />
                        ) : null}
                        {(boxes ?? []).map((box, index) => (
                          <Flex key={box.id} align="center" justify="space-between" wrap>
                            <ActionButton
                              text
                              onClick={() => {
                                bindings.selected.value = box.id
                              }}
                            >
                              {index + 1}
                              {' · '}
                              {categories.find((c) => c.id === box.category_id)?.name ||
                                '类别已删除'}
                            </ActionButton>
                            <ActionButton
                              text
                              type="error"
                              disabled={busy}
                              onClick={() => {
                                bindings.boxes.value = boxes.filter((b) => b.id !== box.id)
                              }}
                            >
                              {'拒绝'}
                            </ActionButton>
                          </Flex>
                        ))}
                        <ActionButton
                          disabled={busy || readonly || !boxes.length}
                          onClick={() => {
                            bindings.boxes.value = []
                          }}
                        >
                          {'拒绝全部候选'}
                        </ActionButton>
                      </Flex>
                    </Card>
                  </Col>
                </Row>
                <ActionButton
                  type="primary"
                  disabled={busy || readonly}
                  loading={busy}
                  onClick={saveReview}
                >
                  {boxes.length ? `确认采纳 ${boxes.length} 个候选` : '完成审核，不新增标注'}
                </ActionButton>
              </>
            ) : (
              <>
                {embedded ? (
                  <Row gutter={[16, 16]}>
                    <Col xs={24} xl={16} xxl={17}>
                      {history}
                    </Col>
                    <Col xs={24} xl={8} xxl={7}>
                      {service}
                    </Col>
                  </Row>
                ) : (
                  <Flex vertical gap={16}>
                    {service}
                    {history}
                  </Flex>
                )}
              </>
            )}
          </Flex>
          {!embedded ? (
            <Flex justify="end" wrap gap="small" style={{ marginBlockStart: 16 }}>
              <ActionButton
                disabled={busy}
                onClick={() => {
                  props.onClose?.()
                }}
              >
                {'关闭'}
              </ActionButton>
            </Flex>
          ) : null}
        </Container>
      </>
    )
  }
})
