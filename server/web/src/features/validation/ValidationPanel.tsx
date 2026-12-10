import { MediaName, Thumbnail } from '../../components/MediaTile'
import { Drawer, Empty, Segmented, Skeleton, Table, Tag, Tooltip } from 'antd'
import './validationReport.css'
import { Flex, Card, Typography } from 'antd'
import { Space, Button } from 'antd'

import RecordMenu from '../../components/RecordMenu'
import {
  ListChecks,
  ClipboardList,
  History,
  Box,
  Database,
  SlidersHorizontal,
  Columns2,
  Plus,
  RefreshCw,
  Square,
} from 'lucide-react'
import { ActionButton, AlertBox, SelectInput } from '../../components/controls'
import PagePagination from '../../components/PagePagination'
import { message, request } from '../../lib/http'
import { activeRoute, navigationService, RouteLink } from '../../lib/navigation'
import { afterMount, derive, onDispose, state, view } from '../../lib/viewModel'
import { runsModels } from '../accounts/session'
import {
  categoryLabel,
  dateLabel,
  imageUrl,
  type Page,
  type Project,
  projectPath,
} from '../projects/api'
import { finished, type ResultCard, type ValidationRun } from './api'
import ComparisonDialog from './ComparisonDialog'
import ReviewAddDialog from './ReviewAddDialog'
import { restoreReviewRow, useReviewReturn } from './reviewReturn'
import ReviewsPanel from './ReviewsPanel'
import ThresholdAnalysis from './ThresholdAnalysis'
import ValidationClassTable from './ValidationClassTable'
import ValidationCreateDialog from './ValidationCreateDialog'
import ValidationImageDialog from './ValidationImageDialog'
import ValidationRuntime from './ValidationRuntime'
import ValidationSummary, { ValidationStatus } from './ValidationSummary'

type Props = { project: Project } & {}
export default view<Props>((props) => {
  const route = activeRoute(),
    router = navigationService(),
    base = projectPath(props.project.id)
  const runs = state<ValidationRun[]>([]),
    selected = state<ValidationRun | null>(null)
  const page = state(1),
    pageSize = state(20),
    total = state(0),
    loading = state(false),
    error = state('')
  const cards = state<ResultCard[]>([]),
    imagePage = state(1),
    imagePageSize = state(12),
    imageTotal = state(0),
    imagesLoading = state(false),
    imagesError = state('')
  const kind = state('problems'),
    category = state<string | null>(null)
  const creating = state(false),
    retry = state<ValidationRun | null>(null),
    modelId = state(''),
    cancelling = state(false)
  const historyOpen = state(false)
  const openedImage = state('')
  const thresholdOpen = state(false)
  const missingReport = state('')
  const comparing = state(false),
    addingReview = state(false),
    reviewMessage = state('')
  const projectBaseline = state<ValidationRun | null>(null)
  const baselineError = state(''),
    baselineBusy = state(false)
  const comparisonBase = state<ValidationRun | null>(null)
  const reviewsView = derive(() => route.query.view === 'reviews')
  const imageIndex = derive(() =>
    cards.value.findIndex((item) => item.image_id === openedImage.value),
  )
  const saved = useReviewReturn((image) =>
    reviewsView.value
      ? undefined
      : {
          view: 'results',
          page: page.value,
          pageSize: pageSize.value,
          kind: kind.value,
          category: category.value,
          imagePage: imagePage.value,
          imagePageSize: imagePageSize.value,
          index: cards.value.findIndex((item) => item.image_id === image),
        },
  )
  const controller = new AbortController()
  let timer: ReturnType<typeof setTimeout> | undefined
  let selectionSequence = 0,
    imagesSequence = 0
  const filters = [
    { value: 'problems', label: '问题图片' },
    { value: 'false_positive', label: '误检' },
    { value: 'false_negative', label: '漏检' },
    { value: 'all', label: '全部图片' },
  ]
  const selectedClass = derive(() =>
    selected.value?.report.categories.find((item) => item.id === category.value),
  )
  const scopeName = derive(() =>
    selectedClass.value ? categoryLabel(selectedClass.value) : '全部类别',
  )
  const issueLabel = derive(() =>
    kind.value === 'false_positive' ? '误检' : kind.value === 'false_negative' ? '漏检' : '',
  )
  const scopeCounts = derive(() => selectedClass.value ?? selected.value?.report)
  const scopeTargetCount = derive(() =>
    kind.value === 'false_positive' ? scopeCounts.value?.fp : scopeCounts.value?.fn,
  )
  const visibleCards = derive(() =>
    cards.value.map((card) => ({ ...card, counts: category.value ? card.category_counts : card })),
  )
  const emptyImageTitle = derive(() => {
    const run = selected.value
    if (!run?.completed)
      return run && finished.has(run.state) ? '没有已完成的图片' : '正在等待首张验证结果'
    if (run.state === 'succeeded' && !run.report.fp && !run.report.fn && kind.value !== 'all')
      return '本次验证未发现误检或漏检'
    return '当前条件下没有图片'
  })
  async function loadImages() {
    const run = selected.value
    if (!run) return
    const sequence = ++imagesSequence
    imagesLoading.value = true
    imagesError.value = ''
    const query = new URLSearchParams({
      page: String(imagePage.value),
      page_size: String(imagePageSize.value),
      kind: kind.value,
    })
    if (category.value) query.set('category', category.value)
    try {
      const result = await request<Page<ResultCard>>(
        `${base}/validations/${run.id}/images?${query}`,
        { signal: controller.signal },
      )
      if (sequence === imagesSequence) {
        cards.value = result.items
        imageTotal.value = result.total
      }
    } catch (cause) {
      if (sequence === imagesSequence && !controller.signal.aborted)
        imagesError.value = message(cause)
    } finally {
      if (sequence === imagesSequence) imagesLoading.value = false
    }
  }
  async function select(run: ValidationRun, restore = false) {
    const sequence = ++selectionSequence
    ++imagesSequence
    selected.value = run
    imagePage.value = restore && saved?.view === 'results' ? saved.imagePage : 1
    cards.value = []
    imageTotal.value = 0
    openedImage.value = ''
    reviewMessage.value = ''
    category.value = restore && saved?.view === 'results' ? saved.category : null
    error.value = ''
    try {
      const value = await request<ValidationRun>(`${base}/validations/${run.id}`, {
        signal: controller.signal,
      })
      if (sequence === selectionSequence) {
        selected.value = value
        await loadImages()
      }
    } catch (cause) {
      if (!controller.signal.aborted && sequence === selectionSequence) error.value = message(cause)
    }
  }
  async function load() {
    if (loading.value || controller.signal.aborted) return
    loading.value = true
    const sequence = selectionSequence
    try {
      const result = await request<Page<ValidationRun>>(
        `${base}/validations?page=${page.value}&page_size=${pageSize.value}`,
        {
          signal: controller.signal,
        },
      )
      runs.value = result.items
      total.value = result.total
      if (!selected.value && result.items[0]) await select(result.items[0])
      else if (selected.value) {
        const id = selected.value.id
        const value = await request<ValidationRun>(`${base}/validations/${id}`, {
          signal: controller.signal,
        })
        if (sequence === selectionSequence && selected.value?.id === id) {
          const changed = value.completed !== selected.value.completed
          selected.value = value
          if (changed) await loadImages()
        }
      }
      error.value = ''
    } catch (cause) {
      if (!controller.signal.aborted) error.value = message(cause)
    } finally {
      loading.value = false
    }
  }
  function schedule() {
    timer = setTimeout(async () => {
      if (!document.hidden && !reviewsView.value) await load()
      if (!controller.signal.aborted) schedule()
    }, 3000)
  }
  async function filterChanged() {
    openedImage.value = ''
    reviewMessage.value = ''
    imagePage.value = 1
    cards.value = []
    imageTotal.value = 0
    await loadImages()
  }
  let galleryHeading: HTMLElement | null = null
  function setImageFilter(value: string | null, issue: string) {
    category.value = value
    kind.value = issue
    void filterChanged()
  }
  function inspectIssue(value: string | null, issue: string) {
    setImageFilter(value, issue)
    galleryHeading?.focus({ preventScroll: true })
    galleryHeading?.scrollIntoView({ block: 'nearest' })
  }
  async function changePage(value: number) {
    page.value = value
    await load()
  }
  async function changeImagePage(value: number) {
    imagePage.value = value
    await loadImages()
  }
  async function navigate(offset: number) {
    const index = imageIndex.value + offset
    if (index >= 0 && index < cards.value.length) openedImage.value = cards.value[index]!.image_id
    else {
      await changeImagePage(imagePage.value + offset)
      if (imagesError.value) return
      const item = offset > 0 ? cards.value[0] : cards.value.at(-1)
      if (item) openedImage.value = item.image_id
    }
  }
  function create(run: ValidationRun | null = null, model = '') {
    comparisonBase.value = null
    retry.value = run
    modelId.value = model
    creating.value = true
  }
  function prepareComparison(reference?: ValidationRun) {
    comparisonBase.value = reference ?? selected.value
    comparing.value = false
    retry.value = null
    modelId.value = reference ? (selected.value?.model_id ?? '') : ''
    creating.value = true
  }
  async function loadBaseline() {
    try {
      const result = await request<{ run: ValidationRun | null }>(`${base}/validation-baseline`, {
        signal: controller.signal,
      })
      projectBaseline.value = result.run
      baselineError.value = ''
    } catch (cause) {
      if (!controller.signal.aborted) baselineError.value = message(cause)
    }
  }
  async function setBaseline() {
    if (!selected.value || baselineBusy.value) return
    baselineBusy.value = true
    try {
      const result = await request<{ run: ValidationRun }>(`${base}/validation-baseline`, {
        method: 'PUT',
        body: JSON.stringify({
          run_id: selected.value.id,
          expected_run_id: projectBaseline.value?.id ?? null,
        }),
        signal: controller.signal,
      })
      projectBaseline.value = result.run
      baselineError.value = ''
    } catch (cause) {
      if (!controller.signal.aborted) baselineError.value = message(cause)
    } finally {
      baselineBusy.value = false
    }
  }
  function useBaseline(source: ValidationRun | null = projectBaseline.value) {
    comparisonBase.value = source
    retry.value = null
    modelId.value = ''
    creating.value = true
  }
  function reviewsAdded(result: { added: number; existing: number }) {
    addingReview.value = false
    reviewMessage.value = `已加入 ${result.added} 张，已有 ${result.existing} 张`
  }
  async function created(run: ValidationRun) {
    creating.value = false
    missingReport.value = ''
    page.value = 1
    await router.replace({ query: {} })
    await select(run)
    await load()
  }
  async function cancel() {
    if (!selected.value || cancelling.value) return
    cancelling.value = true
    const id = selected.value.id
    try {
      const value = await request<ValidationRun>(`${base}/validations/${id}/cancel`, {
        method: 'POST',
        signal: controller.signal,
      })
      if (selected.value?.id === id) selected.value = value
      await load()
    } catch (cause) {
      if (!controller.signal.aborted) error.value = message(cause)
    } finally {
      cancelling.value = false
    }
  }
  afterMount(async () => {
    if (!reviewsView.value && saved?.view === 'results') {
      page.value = saved.page
      pageSize.value = saved.pageSize
      kind.value = saved.kind
      imagePageSize.value = saved.imagePageSize
      try {
        const run = await request<ValidationRun>(
          base + '/validations/' + encodeURIComponent(saved.run),
          { signal: controller.signal },
        )
        await select(run, true)
        await load()
        await loadBaseline()
        if (!controller.signal.aborted) await restoreReviewRow(saved)
      } catch (cause) {
        if (!controller.signal.aborted) error.value = message(cause)
      }
      if (!controller.signal.aborted) schedule()
      return
    }
    await load()
    await loadBaseline()
    if (typeof route.query.task === 'string') {
      try {
        const run = await request<ValidationRun>(
          `${base}/validations/${encodeURIComponent(route.query.task)}`,
          { signal: controller.signal },
        )
        if (!controller.signal.aborted) await select(run)
      } catch (cause) {
        if (!controller.signal.aborted) error.value = message(cause)
      }
    }
    if (typeof route.query.compareModel === 'string') {
      const id = route.query.compareModel
      try {
        const result = await request<Page<ValidationRun>>(
          base + '/validations?completed_model=' + encodeURIComponent(id) + '&page_size=1',
          { signal: controller.signal },
        )
        const run = result.items[0]
        if (run && run.model_id === id) {
          await select(run)
          comparing.value = true
        } else missingReport.value = id
      } catch (cause) {
        if (!controller.signal.aborted) error.value = message(cause)
      }
    }
    schedule()
    if (
      typeof route.query.model === 'string' &&
      !(props.project.archived || !runsModels(props.project))
    ) {
      modelId.value = route.query.model
      if (projectBaseline.value?.model_id !== modelId.value)
        comparisonBase.value = projectBaseline.value
      creating.value = true
    }
  })
  onDispose(() => {
    controller.abort()
    clearTimeout(timer)
    ++selectionSequence
    ++imagesSequence
  })
  const bindings = {
    missingReport,
    loading,
    reviewsView,
    projectBaseline,
    baselineError,
    error,
    runs,
    selected,
    total,
    page,
    pageSize,
    cancelling,
    baselineBusy,
    thresholdOpen,
    comparing,
    category,
    kind,
    issueLabel,
    scopeName,
    imagesLoading,
    imagesError,
    scopeTargetCount,
    scopeCounts,
    imageTotal,
    addingReview,
    reviewMessage,
    cards,
    emptyImageTitle,
    visibleCards,
    openedImage,
    imagePage,
    imagePageSize,
    creating,
    retry,
    modelId,
    comparisonBase,
    imageIndex,
  }
  return () => {
    const missingReport = bindings.missingReport.value

    const loading = bindings.loading.value
    const reviewsView = bindings.reviewsView.value
    const projectBaseline = bindings.projectBaseline.value
    const baselineError = bindings.baselineError.value
    const error = bindings.error.value
    const runs = bindings.runs.value
    const selected = bindings.selected.value

    const total = bindings.total.value

    const page = bindings.page.value
    const pageSize = bindings.pageSize.value
    const cancelling = bindings.cancelling.value
    const baselineBusy = bindings.baselineBusy.value
    const thresholdOpen = bindings.thresholdOpen.value
    const comparing = bindings.comparing.value

    const category = bindings.category.value
    const kind = bindings.kind.value
    const issueLabel = bindings.issueLabel.value
    const scopeName = bindings.scopeName.value
    const imagesLoading = bindings.imagesLoading.value
    const imagesError = bindings.imagesError.value
    const scopeTargetCount = bindings.scopeTargetCount.value
    const scopeCounts = bindings.scopeCounts.value
    const imageTotal = bindings.imageTotal.value
    const addingReview = bindings.addingReview.value
    const reviewMessage = bindings.reviewMessage.value

    const cards = bindings.cards.value
    const emptyImageTitle = bindings.emptyImageTitle.value
    const visibleCards = bindings.visibleCards.value
    const openedImage = bindings.openedImage.value

    const imagePage = bindings.imagePage.value
    const imagePageSize = bindings.imagePageSize.value
    const creating = bindings.creating.value
    const retry = bindings.retry.value
    const modelId = bindings.modelId.value
    const comparisonBase = bindings.comparisonBase.value
    const imageIndex = bindings.imageIndex.value
    const { project } = props
    return (
      <>
        <Flex vertical gap="middle" className="validation-report">
          {missingReport ? (
            <AlertBox showIcon={false}>
              {'此模型还没有完整的验证报告。'}
              {!(project.archived || !runsModels(project)) ? (
                <ActionButton
                  text
                  onClick={() => {
                    create(null, missingReport)
                  }}
                >
                  {'验证此模型'}
                </ActionButton>
              ) : null}
            </AlertBox>
          ) : null}
          <Flex align="center" justify="space-between" wrap gap="middle">
            <nav aria-label="模型验证分区">
              <Space.Compact>
                <RouteLink to={{ query: {} }}>
                  {({ href, navigate }) => (
                    <Button
                      href={href}
                      onClick={navigate}
                      color={!reviewsView ? 'primary' : 'default'}
                      variant={!reviewsView ? 'filled' : 'outlined'}
                      aria-current={!reviewsView ? 'page' : undefined}
                    >
                      <ListChecks size={16} />
                      验证记录
                    </Button>
                  )}
                </RouteLink>
                <RouteLink to={{ query: { view: 'reviews' } }}>
                  {({ href, navigate }) => (
                    <Button
                      href={href}
                      onClick={navigate}
                      color={reviewsView ? 'primary' : 'default'}
                      variant={reviewsView ? 'filled' : 'outlined'}
                      aria-current={reviewsView ? 'page' : undefined}
                    >
                      <ClipboardList size={16} />
                      问题复核
                    </Button>
                  )}
                </RouteLink>
              </Space.Compact>
            </nav>
            <Flex wrap gap="small" align="center">
              {!reviewsView && (
                <>
                  <Button
                    icon={<History size={15} />}
                    disabled={!runs.length && !total}
                    onClick={() => {
                      historyOpen.value = true
                    }}
                  >
                    历史记录{total ? `（${total}）` : ''}
                  </Button>
                  <Tooltip title="刷新">
                    <Button
                      aria-label="刷新"
                      icon={<RefreshCw size={15} />}
                      loading={loading}
                      onClick={load}
                    />
                  </Tooltip>
                </>
              )}
              <ActionButton
                type="primary"
                disabled={project.archived || !runsModels(project)}
                onClick={() => {
                  create()
                }}
              >
                <Plus size={15} />
                {'创建验证'}
              </ActionButton>
            </Flex>
          </Flex>
          {reviewsView ? (
            <ReviewsPanel project={project} onCompare={useBaseline} />
          ) : (
            <>
              {error ? (
                <AlertBox type="error" showIcon={false} role="alert">
                  {error}
                </AlertBox>
              ) : null}
              {!runs.length && !loading ? (
                <Card size="small">
                  <Typography.Title level={5} style={{ marginBlock: 0 }}>
                    {'还没有模型验证记录'}
                  </Typography.Title>
                  <p>{'完成训练后，选择模型与数据集版本，即可逐张检查检测结果。'}</p>
                  <RouteLink to={`/projects/${project.id}/training`}>{'查看模型训练'}</RouteLink>
                </Card>
              ) : null}
              <Drawer
                open={historyOpen.value}
                title="验证历史"
                size={640}
                onClose={() => {
                  historyOpen.value = false
                }}
              >
                <Flex vertical gap={16}>
                  <Table<ValidationRun>
                    size="small"
                    aria-label="选择验证记录"
                    pagination={false}
                    rowKey="id"
                    dataSource={runs}
                    columns={[
                      {
                        title: '验证记录',
                        key: 'run',
                        render: (_, run) => (
                          <Flex vertical align="start">
                            <Button
                              type="link"
                              style={{
                                height: 'auto',
                                padding: 0,
                                textAlign: 'start',
                                whiteSpace: 'normal',
                              }}
                              aria-label={'查看结果 ' + run.name}
                              onClick={() => {
                                historyOpen.value = false
                                void select(run)
                              }}
                            >
                              {run.name}
                            </Button>
                            <Typography.Text type="secondary">
                              {dateLabel(run.created_at)}
                              {selected?.id === run.id ? ' · 当前报告' : ''}
                            </Typography.Text>
                          </Flex>
                        ),
                      },
                      {
                        title: '状态',
                        key: 'status',
                        width: 92,
                        render: (_, run) => <ValidationStatus run={run} />,
                      },
                    ]}
                  />
                  {(total > pageSize || page > 1) && (
                    <PagePagination
                      page={page}
                      total={total}
                      pageSize={pageSize}
                      busy={loading}
                      onChange={changePage}
                      onSizeChange={(value) => {
                        bindings.pageSize.value = value
                        void changePage(1)
                      }}
                    />
                  )}
                </Flex>
              </Drawer>
              {projectBaseline && (
                <Flex component="section" wrap align="center" gap="small" aria-label="项目评估基准">
                  <Typography.Title level={5} style={{ marginBlock: 0 }}>
                    项目评估基准
                  </Typography.Title>
                  <Button
                    size="small"
                    type="text"
                    onClick={() => select(projectBaseline)}
                    style={{ maxWidth: '100%' }}
                    aria-label={`查看基准 ${projectBaseline.name}`}
                  >
                    <Typography.Text ellipsis title={projectBaseline.name}>
                      {projectBaseline.name}
                    </Typography.Text>
                  </Button>
                  <Typography.Text type="secondary">
                    {projectBaseline.context.dataset_name} ·{' '}
                    {projectBaseline.options.split === 'val' ? '验证集' : '测试集'}
                  </Typography.Text>
                  <ActionButton
                    size="small"
                    disabled={project.archived || !runsModels(project)}
                    onClick={() => useBaseline()}
                  >
                    按基准验证模型
                  </ActionButton>
                </Flex>
              )}
              {baselineError && (
                <AlertBox type="warning" title="项目基准读取或更新失败">
                  {baselineError}
                  <ActionButton size="tiny" onClick={loadBaseline}>
                    刷新基准
                  </ActionButton>
                </AlertBox>
              )}
              {selected ? (
                <Flex vertical gap={16}>
                  <Card
                    className="validation-overview"
                    styles={{ body: { display: 'grid', gap: 16 } }}
                  >
                    <Flex align="center" justify="space-between" wrap gap="middle">
                      <Flex vertical gap={6}>
                        <Flex align="center" wrap gap="small">
                          <Typography.Title level={4} style={{ marginBlock: 0 }}>
                            {selected.name}
                          </Typography.Title>
                          <ValidationStatus run={selected} />
                        </Flex>
                        <Flex wrap gap="middle" className="report-secondary">
                          <Space size={6}>
                            <Box size={14} aria-hidden />
                            模型 {selected.context.model_name}
                          </Space>
                          <Space size={6}>
                            <Database size={14} aria-hidden />
                            数据集 {selected.context.dataset_name} ·{' '}
                            {selected.options.split === 'val' ? '验证集' : '测试集'}
                          </Space>
                        </Flex>
                      </Flex>
                      <Flex wrap gap="small" align="center">
                        {!finished.has(selected.state) ? (
                          <ActionButton
                            loading={cancelling}
                            disabled={selected.cancel_requested || !runsModels(project)}
                            onClick={cancel}
                          >
                            <Square size={14} />
                            {selected.cancel_requested ? '正在取消' : '取消验证'}
                          </ActionButton>
                        ) : selected.state !== 'succeeded' ? (
                          <ActionButton
                            disabled={project.archived || !runsModels(project)}
                            onClick={() => {
                              create(selected)
                            }}
                          >
                            {'重新创建验证'}
                          </ActionButton>
                        ) : null}
                        {selected.state === 'succeeded' ? (
                          <ActionButton
                            onClick={() => {
                              bindings.thresholdOpen.value = true
                            }}
                          >
                            <SlidersHorizontal size={14} />
                            {'阈值分析'}
                          </ActionButton>
                        ) : null}
                        {selected.state === 'succeeded' ? (
                          <ActionButton
                            onClick={() => {
                              bindings.comparing.value = true
                            }}
                          >
                            <Columns2 size={14} />
                            {'对比模型'}
                          </ActionButton>
                        ) : null}
                        {selected.state === 'succeeded' && (
                          <RecordMenu
                            label="更多验证操作"
                            items={[
                              {
                                label: '重新创建验证',
                                disabled: project.archived || !runsModels(project),
                                select: () => create(selected),
                              },
                              {
                                label:
                                  projectBaseline?.id === selected.id
                                    ? '当前项目基准'
                                    : '设为项目基准',
                                disabled:
                                  baselineBusy ||
                                  project.archived ||
                                  !runsModels(project) ||
                                  projectBaseline?.id === selected.id,
                                select: setBaseline,
                              },
                            ]}
                          />
                        )}
                      </Flex>
                    </Flex>
                    {selected.error ? (
                      <AlertBox
                        type={selected.state === 'failed' ? 'error' : 'warning'}
                        title="执行提示"
                      >
                        {selected.error}
                      </AlertBox>
                    ) : null}
                    <ValidationSummary
                      run={selected}
                      kind={kind}
                      category={category}
                      onInspect={inspectIssue}
                    />
                    {(selected.context.warnings ?? []).map((warning) => (
                      <AlertBox key={warning} type="warning" showIcon={false}>
                        {warning}
                      </AlertBox>
                    ))}
                  </Card>
                  <Flex wrap gap={16} align="stretch" className="report-evidence">
                    <Card
                      className="report-gallery"
                      styles={{ body: { display: 'grid', gap: 14 } }}
                    >
                      <section aria-label="逐图检查" className="gallery-content">
                        <Flex
                          component="header"
                          align="center"
                          wrap
                          justify="space-between"
                          gap="small"
                        >
                          <div>
                            <Typography.Title
                              level={5}
                              style={{ marginBlock: 0 }}
                              ref={(node) => {
                                galleryHeading = node
                              }}
                              tabIndex={-1}
                            >
                              {issueLabel
                                ? issueLabel + '图片'
                                : kind === 'all'
                                  ? '全部图片'
                                  : '问题图片'}
                            </Typography.Title>
                            <Typography.Text type="secondary" role="status">
                              {scopeName}
                              {!imagesLoading && !imagesError ? (
                                <>
                                  {' · '}
                                  {issueLabel ? (
                                    <>
                                      {issueLabel} {scopeTargetCount}
                                      {' 个目标，涉及 '}
                                    </>
                                  ) : kind === 'problems' ? (
                                    <>
                                      {'误检 '}
                                      {scopeCounts?.fp}
                                      {' 个、漏检 '}
                                      {scopeCounts?.fn}
                                      {' 个，涉及 '}
                                    </>
                                  ) : null}
                                  {imageTotal}
                                  {' 张图片'}
                                </>
                              ) : null}
                            </Typography.Text>
                          </div>
                          {selected.state === 'succeeded' ? (
                            <Flex wrap gap="small" align="center">
                              <ActionButton
                                size="small"
                                disabled={
                                  project.archived ||
                                  !runsModels(project) ||
                                  imagesLoading ||
                                  !!imagesError ||
                                  !imageTotal ||
                                  (scopeCounts?.fp ?? 0) + (scopeCounts?.fn ?? 0) === 0
                                }
                                onClick={() => {
                                  bindings.addingReview.value = true
                                }}
                              >
                                {'将筛选问题加入复核'}
                              </ActionButton>
                              <RouteLink to={{ query: { view: 'reviews', run: selected.id } }}>
                                {'查看本次复核列表'}
                              </RouteLink>
                            </Flex>
                          ) : null}
                        </Flex>
                        {reviewMessage ? <p role="status">{reviewMessage}</p> : null}
                        <Flex wrap gap="small">
                          <Segmented
                            aria-label="结果筛选"
                            options={filters}
                            value={kind}
                            onChange={(value) => {
                              bindings.kind.value = value
                              void filterChanged()
                            }}
                          />
                          <SelectInput
                            style={{ flex: '1 1 150px', minWidth: 0, maxWidth: 200 }}
                            value={category}
                            onUpdateValue={(value) => {
                              bindings.category.value = value
                              filterChanged()
                            }}
                            aria-label="类别筛选"
                            clearable
                            filterable
                            placeholder="全部类别"
                            options={selected.context.categories.map((item) => ({
                              value: item.id,
                              label: categoryLabel(item),
                            }))}
                          />
                        </Flex>
                        {imagesError ? (
                          <AlertBox type="error" showIcon={false} role="alert">
                            {imagesError}
                            <ActionButton size="tiny" onClick={loadImages}>
                              {'重试加载图片'}
                            </ActionButton>
                          </AlertBox>
                        ) : null}
                        {imagesLoading ? (
                          <Skeleton active title={false} paragraph={{ rows: 3 }} />
                        ) : !cards.length && !imagesError ? (
                          <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={emptyImageTitle}>
                            {selected.completed > 0 && (kind !== 'all' || category) ? (
                              <ActionButton
                                size="small"
                                onClick={() => {
                                  setImageFilter(null, 'all')
                                }}
                              >
                                {'查看全部图片'}
                              </ActionButton>
                            ) : null}
                          </Empty>
                        ) : null}
                        {!imagesError && !imagesLoading ? (
                          <div className="report-images">
                            {(visibleCards ?? []).map((card) => (
                              <Card
                                hoverable
                                size="small"
                                className="report-image"
                                key={card.image_id}
                                cover={
                                  <Thumbnail
                                    src={imageUrl(project.id, card.image_id, 'thumbnail')}
                                    name=""
                                  />
                                }
                              >
                                <Button
                                  type="text"
                                  className="report-image-open"
                                  data-review-row={selected.id + '/' + card.image_id}
                                  aria-label={`查看 ${card.filename}`}
                                  onClick={() => {
                                    bindings.openedImage.value = card.image_id
                                  }}
                                />
                                <Flex vertical gap={8}>
                                  <MediaName name={card.filename} />
                                  {card.counts && (
                                    <Flex wrap align="center" gap={6}>
                                      {card.counts.fp > 0 && (
                                        <Tag color="orange" variant="filled">
                                          误检 {card.counts.fp}
                                        </Tag>
                                      )}
                                      {card.counts.fn > 0 && (
                                        <Tag color="red" variant="filled">
                                          漏检 {card.counts.fn}
                                        </Tag>
                                      )}
                                      <Typography.Text type="secondary">
                                        正确 {card.counts.tp}
                                      </Typography.Text>
                                    </Flex>
                                  )}
                                  {card.limit_reached && (
                                    <Typography.Text type="secondary">
                                      预测数量达到上限
                                    </Typography.Text>
                                  )}
                                </Flex>
                              </Card>
                            ))}
                          </div>
                        ) : null}
                        {imageTotal > imagePageSize || imagePage > 1 ? (
                          <PagePagination
                            page={imagePage}
                            total={imageTotal}
                            pageSize={imagePageSize}
                            busy={imagesLoading}
                            onChange={changeImagePage}
                            onSizeChange={(event) => {
                              bindings.imagePageSize.value = event
                              changeImagePage(1)
                            }}
                          />
                        ) : null}
                      </section>
                    </Card>
                    {selected.completed > 0 && (
                      <ValidationClassTable
                        run={selected}
                        category={category}
                        kind={kind}
                        onInspect={inspectIssue}
                      />
                    )}
                  </Flex>
                  <ValidationRuntime run={selected} />
                </Flex>
              ) : null}
            </>
          )}
          {creating ? (
            <ValidationCreateDialog
              projectId={project.id}
              retry={retry}
              modelId={modelId}
              comparisonBase={comparisonBase}
              onClose={() => {
                bindings.creating.value = false
              }}
              onCreated={created}
            />
          ) : null}
          {openedImage && selected ? (
            <ValidationImageDialog
              projectId={project.id}
              run={selected}
              editable={!(project.archived || !runsModels(project))}
              imageId={openedImage}
              kind={kind}
              categoryId={category}
              previous={imageIndex > 0 || imagePage > 1}
              next={(imagePage - 1) * imagePageSize + imageIndex + 1 < imageTotal}
              onClose={() => {
                bindings.openedImage.value = ''
              }}
              onNavigate={navigate}
            />
          ) : null}
          {thresholdOpen && selected ? (
            <ThresholdAnalysis
              projectId={project.id}
              run={selected}
              editable={!(project.archived || !runsModels(project))}
              onClose={() => {
                bindings.thresholdOpen.value = false
              }}
            />
          ) : null}
          {comparing && selected ? (
            <ComparisonDialog
              projectId={project.id}
              run={selected}
              editable={!(project.archived || !runsModels(project))}
              onClose={() => {
                bindings.comparing.value = false
              }}
              onPrepare={prepareComparison}
            />
          ) : null}
          {addingReview && selected ? (
            <ReviewAddDialog
              projectId={project.id}
              runId={selected.id}
              kind={kind}
              category={category}
              categoryLabel={category ? scopeName : undefined}
              onClose={() => {
                bindings.addingReview.value = false
              }}
              onAdded={reviewsAdded}
            />
          ) : null}
        </Flex>
      </>
    )
  }
})
