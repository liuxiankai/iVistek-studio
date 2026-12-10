import { Flex, Typography } from 'antd'
import { ArrowLeft, ArrowRight, RotateCcw } from 'lucide-react'
import AppDialog from '../../components/AppDialog'
import { ActionButton, AlertBox, CheckInput, StatusTag } from '../../components/controls'
import { message, request } from '../../lib/http'
import { RouteLink } from '../../lib/navigation'
import { derive, observe, onDispose, state, view } from '../../lib/viewModel'
import { categoryLabel, projectPath } from '../projects/api'
import type { ImageResult, ResultBox, ValidationRun } from './api'
import { confusionPairs } from './confusionPairs'
import ResultOverlay from './ResultOverlay'
import ReviewAddDialog from './ReviewAddDialog'
type Props = {
  projectId: string
  categoryId?: string | null
  kind?: string
  editable?: boolean
  run: ValidationRun
  imageId: string
  previous: boolean
  next: boolean
} & { onClose?: (...args: []) => void; onNavigate?: (...args: [offset: number]) => void }
export default view<Props>((props) => {
  const detail = state<ImageResult | null>(null),
    error = state(''),
    loading = state(false),
    imageError = state(false)
  const categoryOnly = state(true)
  const sourceCategory = derive(() =>
    props.run.context.categories.find((c) => c.id === props.categoryId),
  )
  const visibleCategory = derive(() => (categoryOnly.value ? sourceCategory.value?.id : undefined))
  const issueStatus = derive(() =>
    props.kind === 'false_positive' ? 'fp' : props.kind === 'false_negative' ? 'fn' : undefined,
  )
  const showTruth = state(true),
    showPredictions = state(true),
    problemsOnly = state(!!props.categoryId && !!issueStatus.value)
  const displayDetail = derive(() => {
    const image = detail.value
    if (!image || !problemsOnly.value || !issueStatus.value || !props.categoryId) return image
    return {
      ...image,
      truth: image.truth.filter((box) => box.status === issueStatus.value),
      predictions: image.predictions.filter((box) => box.status === issueStatus.value),
    }
  })
  const reviewable = derive(() => {
    const matches = (box: ResultBox) =>
      (!props.categoryId || box.category_id === props.categoryId) &&
      (issueStatus.value ? box.status === issueStatus.value : box.status !== 'tp')
    return detail.value?.predictions.some(matches) || detail.value?.truth.some(matches)
  })
  const view = state({ zoom: 1, x: 0, y: 0 })
  const showDetails = state(false)
  const pairs = derive(() => {
    if (!detail.value) return []
    const all = confusionPairs(detail.value, props.run.options.match_iou)
    if (!visibleCategory.value) return all
    return all.filter(
      ({ truth, prediction }) =>
        truth.category_id === visibleCategory.value ||
        prediction.category_id === visibleCategory.value,
    )
  })
  const pairIndex = state<number | null>(null)
  const pair = derive(() => (pairIndex.value === null ? undefined : pairs.value[pairIndex.value]))
  const overlayDetail = derive(() =>
    pair.value && detail.value
      ? { ...detail.value, truth: [pair.value.truth], predictions: [pair.value.prediction] }
      : displayDetail.value,
  )
  function focusPair(index: number | null) {
    pairIndex.value = index
    reset()
  }
  const addingReview = state(false),
    reviewMessage = state('')
  let controller: AbortController | undefined
  const labels = { tp: '正确', fp: '误检', fn: '漏检' }
  const boxes = derive(() =>
    [
      ...(showTruth.value
        ? (displayDetail.value?.truth ?? []).map((box) => ({ ...box, layer: 'truth' as const }))
        : []),
      ...(showPredictions.value
        ? (displayDetail.value?.predictions ?? []).map((box) => ({
            ...box,
            layer: 'prediction' as const,
          }))
        : []),
    ].filter(
      (box) =>
        (!visibleCategory.value || box.category_id === visibleCategory.value) &&
        (!problemsOnly.value || box.status !== 'tp'),
    ),
  )
  function label(box: ResultBox) {
    const category = props.run.context.categories.find((item) => item.id === box.category_id)
    return `${category ? categoryLabel(category) : box.category_id}${box.confidence === null ? '' : ` ${(box.confidence * 100).toFixed(0)}%`}`
  }
  function reset() {
    view.value = { zoom: 1, x: 0, y: 0 }
  }
  function reviewAdded() {
    addingReview.value = false
    reviewMessage.value = '已加入复核列表'
  }
  observe(
    [() => props.projectId, () => props.run.id, () => props.imageId],
    async ([projectId, runId, id]) => {
      controller?.abort()
      const current = new AbortController()
      controller = current
      detail.value = null
      error.value = ''
      loading.value = true
      imageError.value = false
      reviewMessage.value = ''
      pairIndex.value = null
      reset()
      try {
        const result = await request<ImageResult>(
          `${projectPath(projectId)}/validations/${runId}/images/${id}`,
          { signal: current.signal },
        )
        if (!current.signal.aborted) detail.value = result
      } catch (cause) {
        if (!current.signal.aborted) error.value = message(cause)
      } finally {
        if (!current.signal.aborted) loading.value = false
      }
    },
    { immediate: true },
  )
  onDispose(() => controller?.abort())
  const bindings = {
    detail,
    reviewable,
    addingReview,
    reviewMessage,
    sourceCategory,
    loading,
    error,
    imageError,
    pairIndex,
    pair,
    pairs,
    categoryOnly,
    showTruth,
    showPredictions,
    problemsOnly,
    issueStatus,
    view,
    showDetails,
    overlayDetail,
    visibleCategory,
    boxes,
  }
  return () => {
    const detail = bindings.detail.value
    const reviewable = bindings.reviewable.value
    const addingReview = bindings.addingReview.value
    const reviewMessage = bindings.reviewMessage.value
    const sourceCategory = bindings.sourceCategory.value
    const loading = bindings.loading.value
    const error = bindings.error.value
    const imageError = bindings.imageError.value
    const pairIndex = bindings.pairIndex.value
    const pair = bindings.pair.value
    const pairs = bindings.pairs.value
    const categoryOnly = bindings.categoryOnly.value

    const showTruth = bindings.showTruth.value
    const showPredictions = bindings.showPredictions.value
    const problemsOnly = bindings.problemsOnly.value
    const issueStatus = bindings.issueStatus.value
    const view = bindings.view.value
    const showDetails = bindings.showDetails.value
    const overlayDetail = bindings.overlayDetail.value
    const visibleCategory = bindings.visibleCategory.value
    const boxes = bindings.boxes.value
    const { run, editable, projectId, categoryId, imageId, previous, next, kind } = props
    return (
      <>
        <AppDialog
          title="检测结果对照"
          wide
          onClose={() => {
            props.onClose?.()
          }}
        >
          <Flex vertical gap="middle">
            <Flex align="center" justify="space-between" wrap gap="middle">
              <div>
                <Typography.Title level={5} style={{ marginBlock: 0 }}>
                  {detail?.filename ?? '正在加载图片'}
                </Typography.Title>
                <p>
                  {run.context.model_name}
                  {' · '}
                  {run.context.dataset_name}
                  {detail ? (
                    <>
                      {' · 全图误检 '}
                      {detail.predictions.filter((box) => box.status === 'fp').length}
                      {' · 漏检 '}
                      {detail.truth.filter((box) => box.status === 'fn').length}
                    </>
                  ) : null}
                </p>
              </div>
              <Flex wrap gap="small" align="center">
                {editable && run.state === 'succeeded' && reviewable ? (
                  <Flex wrap gap="small" align="center">
                    <ActionButton
                      size="small"
                      onClick={() => {
                        bindings.addingReview.value = true
                      }}
                    >
                      {'将此图加入复核'}
                    </ActionButton>
                    {reviewMessage ? <span>{reviewMessage}</span> : null}
                    {reviewMessage ? (
                      <RouteLink
                        to={{
                          path: `/projects/${projectId}/annotate`,
                          query: { review: run.id, image: imageId, sourceCategory: categoryId },
                        }}
                      >
                        {'打开标注复核'}
                      </RouteLink>
                    ) : null}
                  </Flex>
                ) : null}
                <ActionButton
                  disabled={!previous || loading}
                  aria-label="上一张"
                  onClick={() => {
                    props.onNavigate?.(-1)
                  }}
                >
                  <ArrowLeft size={16} />
                </ActionButton>
                <ActionButton
                  disabled={!next || loading}
                  aria-label="下一张"
                  onClick={() => {
                    props.onNavigate?.(1)
                  }}
                >
                  <ArrowRight size={16} />
                </ActionButton>
              </Flex>
            </Flex>
            {error || imageError ? (
              <AlertBox type="error" showIcon={false} role="alert">
                {error || '图片加载失败，请检查原图文件。'}
              </AlertBox>
            ) : null}
            {detail?.limit_reached ? (
              <AlertBox type="warning" showIcon={false}>
                {'此图片达到 1000 个预测框上限，可能有预测被截断。'}
              </AlertBox>
            ) : null}
            {pair && pairIndex !== null ? (
              <div>
                <strong>{'疑似错类'}</strong>
                <span>
                  {'标注 '}
                  {label(pair.truth)}
                  {' → 预测 '}
                  {label(pair.prediction)}
                </span>
                <span>
                  {'IoU '}
                  {pair.iou.toFixed(2)}
                </span>
                <div>
                  <ActionButton
                    size="small"
                    aria-label="上一组错类"
                    disabled={pairIndex === 0}
                    onClick={() => {
                      focusPair(pairIndex - 1)
                    }}
                  >
                    <ArrowLeft size={14} />
                  </ActionButton>
                  <span>
                    {pairIndex + 1}
                    {' / '}
                    {pairs.length}
                  </span>
                  <ActionButton
                    size="small"
                    aria-label="下一组错类"
                    disabled={pairIndex + 1 >= pairs.length}
                    onClick={() => {
                      focusPair(pairIndex + 1)
                    }}
                  >
                    <ArrowRight size={14} />
                  </ActionButton>
                </div>
                <ActionButton
                  size="small"
                  onClick={() => {
                    focusPair(null)
                  }}
                >
                  {'返回全图对照'}
                </ActionButton>
              </div>
            ) : (
              <div>
                {sourceCategory ? (
                  <CheckInput
                    checked={categoryOnly}
                    onUpdateChecked={(value) => {
                      bindings.categoryOnly.value = value
                    }}
                  >
                    {'只看 '}
                    {categoryLabel(sourceCategory)}
                  </CheckInput>
                ) : null}
                <CheckInput
                  checked={showTruth}
                  onUpdateChecked={(value) => {
                    bindings.showTruth.value = value
                  }}
                  aria-label="人工标注"
                >
                  <i aria-hidden="true" />
                  {'人工标注'}
                </CheckInput>
                <CheckInput
                  checked={showPredictions}
                  onUpdateChecked={(value) => {
                    bindings.showPredictions.value = value
                  }}
                  aria-label="模型预测"
                >
                  <i aria-hidden="true" />
                  {'模型预测'}
                </CheckInput>
                <CheckInput
                  checked={problemsOnly}
                  onUpdateChecked={(value) => {
                    bindings.problemsOnly.value = value
                  }}
                >
                  {categoryId && issueStatus ? '只看' + labels[issueStatus] + '框' : '只看问题框'}
                </CheckInput>
                <ActionButton size="small" onClick={reset}>
                  <RotateCcw size={14} />
                  {'适应画面'}
                </ActionButton>
                <span>
                  {'滚轮缩放，拖动查看 · '}
                  {Math.round(view.zoom * 100)}
                  {'%'}
                </span>
                {pairs.length ? (
                  <ActionButton
                    size="small"
                    onClick={() => {
                      focusPair(0)
                    }}
                  >
                    {'疑似错类（'}
                    {pairs.length}
                    {'）'}
                  </ActionButton>
                ) : null}
                <ActionButton
                  size="small"
                  aria-expanded={showDetails}
                  onClick={() => {
                    bindings.showDetails.value = !showDetails
                  }}
                >
                  {'框明细'}
                </ActionButton>
              </div>
            )}
            {loading ? (
              <div>{'正在加载检测结果…'}</div>
            ) : overlayDetail ? (
              <div>
                <ResultOverlay
                  view={view}
                  onUpdateView={(value) => {
                    bindings.view.value = value
                  }}
                  projectId={projectId}
                  detail={overlayDetail}
                  categoryId={pair ? undefined : visibleCategory}
                  categories={run.context.categories}
                  showTruth={!!pair || showTruth}
                  showPredictions={!!pair || showPredictions}
                  problemsOnly={problemsOnly}
                  onError={() => {
                    bindings.imageError.value = true
                  }}
                />
                {showDetails && !pair ? (
                  <aside>
                    <Typography.Title level={5} style={{ marginBlock: 0 }}>
                      {'当前显示 '}
                      {boxes.length}
                      {' 个框'}
                    </Typography.Title>
                    {!boxes.length ? <p>{'当前条件下没有目标框。'}</p> : null}
                    {(boxes ?? []).map((box) => (
                      <div key={`${box.layer}-${box.id}`}>
                        <StatusTag
                          size="small"
                          bordered={false}
                          type={
                            box.status === 'fp'
                              ? 'error'
                              : box.status === 'fn'
                                ? 'warning'
                                : 'success'
                          }
                        >
                          {labels[box.status]}
                        </StatusTag>
                        <div>
                          <strong>{label(box)}</strong>
                          <Typography.Text type="secondary">
                            {box.layer === 'truth' ? '人工标注' : '模型预测'}
                          </Typography.Text>
                        </div>
                      </div>
                    ))}
                  </aside>
                ) : null}
              </div>
            ) : null}
          </Flex>
        </AppDialog>
        {addingReview ? (
          <ReviewAddDialog
            projectId={projectId}
            runId={run.id}
            imageId={imageId}
            kind={kind}
            category={categoryId}
            categoryLabel={sourceCategory && categoryLabel(sourceCategory)}
            onClose={() => {
              bindings.addingReview.value = false
            }}
            onAdded={reviewAdded}
          />
        ) : null}
      </>
    )
  }
})
