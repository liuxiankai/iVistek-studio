import { Flex, Typography } from 'antd'
import { ArrowLeft, ArrowRight, RotateCcw } from 'lucide-react'
import AppDialog from '../../components/AppDialog'
import { ActionButton, AlertBox, CheckInput } from '../../components/controls'
import { message, request } from '../../lib/http'
import { observe, onDispose, state, view } from '../../lib/viewModel'
import { projectPath } from '../projects/api'
import ResultOverlay from './ResultOverlay'
import type { Comparison, ImageResult } from './api'

type Props = {
  projectId: string
  categoryId?: string
  categoryLabel?: string
  thresholdMode?: boolean
  comparison: Comparison
  imageId: string
  previous: boolean
  next: boolean
} & { onClose?: (...args: []) => void; onNavigate?: (...args: [offset: number]) => void }
export default view<Props>((props) => {
  const details = state<ImageResult[]>([]),
    loading = state(false),
    error = state(''),
    imageError = state(false)
  const showTruth = state(true),
    showPredictions = state(true),
    problemsOnly = state(false)
  const view = state({ zoom: 1, x: 0, y: 0 })
  let controller: AbortController | undefined
  observe(
    () => [props.imageId, props.comparison.baseline.id, props.comparison.candidate.id],
    async () => {
      controller?.abort()
      const current = new AbortController()
      controller = current
      loading.value = true
      error.value = ''
      imageError.value = false
      details.value = []
      view.value = { zoom: 1, x: 0, y: 0 }
      try {
        const results = await Promise.all(
          [props.comparison.baseline, props.comparison.candidate].map((run) =>
            request<ImageResult>(
              `${projectPath(props.projectId)}/validations/${run.id}/images/${props.imageId}`,
              { signal: current.signal },
            ),
          ),
        )
        if (!current.signal.aborted) details.value = results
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
    details,
    loading,
    showTruth,
    showPredictions,
    problemsOnly,
    view,
    error,
    imageError,
  }
  return () => {
    const details = bindings.details.value
    const loading = bindings.loading.value
    const showTruth = bindings.showTruth.value
    const showPredictions = bindings.showPredictions.value
    const problemsOnly = bindings.problemsOnly.value
    const view = bindings.view.value
    const error = bindings.error.value
    const imageError = bindings.imageError.value
    const { thresholdMode, categoryLabel, previous, next, comparison, projectId, categoryId } =
      props
    return (
      <>
        <AppDialog
          title={thresholdMode ? '同图阈值对比' : '同图模型对比'}
          wide
          onClose={() => {
            props.onClose?.()
          }}
        >
          <Flex vertical gap="middle">
            <Flex align="center" justify="space-between" wrap gap="middle">
              <div>
                <Typography.Title level={5} style={{ marginBlock: 0 }}>
                  {details[0]?.filename ?? '正在加载图片'}
                </Typography.Title>
                {categoryLabel ? <p>{categoryLabel}</p> : null}
                <p>{'左右画面同步缩放和拖动。虚线为标注；红色误检，橙色漏检，绿色正确。'}</p>
              </div>
              <Flex wrap gap="small" align="center">
                <ActionButton
                  disabled={loading || !previous}
                  aria-label="上一张对比图片"
                  onClick={() => {
                    props.onNavigate?.(-1)
                  }}
                >
                  <ArrowLeft size={16} />
                </ActionButton>
                <ActionButton
                  disabled={loading || !next}
                  aria-label="下一张对比图片"
                  onClick={() => {
                    props.onNavigate?.(1)
                  }}
                >
                  <ArrowRight size={16} />
                </ActionButton>
              </Flex>
            </Flex>
            <div>
              <CheckInput
                checked={showTruth}
                onUpdateChecked={(value) => {
                  bindings.showTruth.value = value
                }}
              >
                {'人工标注'}
              </CheckInput>
              <CheckInput
                checked={showPredictions}
                onUpdateChecked={(value) => {
                  bindings.showPredictions.value = value
                }}
              >
                {'模型预测'}
              </CheckInput>
              <CheckInput
                checked={problemsOnly}
                onUpdateChecked={(value) => {
                  bindings.problemsOnly.value = value
                }}
              >
                {'只看问题框'}
              </CheckInput>
              <ActionButton
                size="small"
                onClick={() => {
                  bindings.view.value = { zoom: 1, x: 0, y: 0 }
                }}
              >
                <RotateCcw size={14} />
                {'适应画面'}
              </ActionButton>
              <span>
                {Math.round(view.zoom * 100)}
                {'%'}
              </span>
            </div>
            {error || imageError ? (
              <AlertBox type="error" showIcon={false} role="alert">
                {error || '原图加载失败，请检查图片文件。'}
              </AlertBox>
            ) : null}
            {details.some((item) => item.limit_reached) ? (
              <AlertBox type="warning" showIcon={false}>
                {'此图片至少一侧达到预测数量上限，预测可能被截断。'}
              </AlertBox>
            ) : null}
            {loading ? (
              <p>{'正在加载两组检测结果…'}</p>
            ) : (
              <div>
                {(details ?? []).map((detail, index) => (
                  <section key={index}>
                    <Typography.Title level={5} style={{ marginBlock: 0 }}>
                      {thresholdMode
                        ? `阈值 ${(index === 0 ? comparison.baseline : comparison.candidate).options.confidence}`
                        : index === 0
                          ? '基准模型'
                          : '当前模型'}
                      {' · '}
                      {
                        (index === 0 ? comparison.baseline : comparison.candidate).context
                          .model_name
                      }
                    </Typography.Title>
                    <ResultOverlay
                      view={view}
                      onUpdateView={(value) => {
                        bindings.view.value = value
                      }}
                      projectId={projectId}
                      detail={detail}
                      categoryId={categoryId}
                      categories={
                        (index === 0 ? comparison.baseline : comparison.candidate).context
                          .categories
                      }
                      showTruth={showTruth}
                      showPredictions={showPredictions}
                      problemsOnly={problemsOnly}
                      onError={() => {
                        bindings.imageError.value = true
                      }}
                    />
                  </section>
                ))}
              </div>
            )}
          </Flex>
        </AppDialog>
      </>
    )
  }
})
