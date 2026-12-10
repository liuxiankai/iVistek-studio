import { useImageViewport } from '../../components/useImageViewport'
import { derive, observe, view } from '../../lib/viewModel'
import { categoryLabel, imageUrl } from '../projects/api'
import type { EvaluationCategory, ImageResult, ResultBox } from './api'
type Viewport = { zoom: number; x: number; y: number }
type Props = {
  view: Viewport
  onUpdateView?: (value: Viewport) => void
  categoryId?: string
  projectId: string
  detail: ImageResult
  categories: EvaluationCategory[]
  showTruth: boolean
  showPredictions: boolean
  problemsOnly: boolean
} & { onError?: (...args: []) => void }
export default view<Props>((props) => {
  const view = derive({
    get: () => props.view,
    set: (value: Viewport) => props.onUpdateView?.(value),
  })
  const colors = { tp: '#16836a', fp: '#db3e47', fn: '#b86a00' }
  const boxes = derive(() =>
    [
      ...(props.showPredictions
        ? props.detail.predictions.map((box) => ({ ...box, layer: 'prediction' as const }))
        : []),
      ...(props.showTruth
        ? props.detail.truth.map((box) => ({ ...box, layer: 'truth' as const }))
        : []),
    ].filter(
      (box) =>
        (!props.categoryId || box.category_id === props.categoryId) &&
        (!props.problemsOnly || box.status !== 'tp'),
    ),
  )
  const fontSize = derive(() => Math.max(props.detail.width, props.detail.height) / 65)
  function label(box: ResultBox) {
    const category = props.categories.find((item) => item.id === box.category_id)
    return `${category ? categoryLabel(category) : box.category_id}${box.confidence === null ? '' : ` ${(box.confidence * 100).toFixed(0)}%`}`
  }
  const { viewport, wheel, pointerDown, pointerMove, stopDrag } = useImageViewport(view)
  observe(() => props.detail.image_id, stopDrag)
  const bindings = { viewport, view, boxes, fontSize }
  return () => {
    const view = bindings.view.value

    const boxes = bindings.boxes.value
    const fontSize = bindings.fontSize.value
    const { detail, projectId } = props
    return (
      <>
        <div
          ref={bindings.viewport.bind}
          onWheel={(event) => {
            event.preventDefault()
            wheel(event)
          }}
          onPointerDown={pointerDown}
          onPointerMove={pointerMove}
          onPointerUp={stopDrag}
          onPointerCancel={stopDrag}
          onLostPointerCapture={stopDrag}
          style={{ height: '55vh', overflow: 'hidden', touchAction: 'none' }}
        >
          <svg
            width="100%"
            height="100%"
            viewBox={`0 0 ${detail.width} ${detail.height}`}
            role="img"
            aria-label="人工标注与模型预测叠加画面"
            style={Object.assign(
              {},
              { transform: `translate(${view.x * 100}%, ${view.y * 100}%) scale(${view.zoom})` },
            )}
          >
            <image
              href={imageUrl(projectId, detail.image_id, 'original')}
              width={detail.width}
              height={detail.height}
              onError={() => {
                props.onError?.()
              }}
            />
            {(boxes ?? []).map((box) => (
              <g key={`${box.layer}-${box.id}`} data-layer={box.layer} data-status={box.status}>
                <rect
                  x={box.x * detail.width}
                  y={box.y * detail.height}
                  width={box.width * detail.width}
                  height={box.height * detail.height}
                  fill="none"
                  stroke={colors[box.status]}
                  strokeWidth="2"
                  strokeDasharray={box.layer === 'truth' ? '6 4' : undefined}
                  vectorEffect="non-scaling-stroke"
                />
                <text
                  x={box.x * detail.width + fontSize / 4}
                  y={Math.max(
                    fontSize,
                    box.y * detail.height + (box.layer === 'truth' ? fontSize : -fontSize / 3),
                  )}
                  fontSize={fontSize}
                  fontWeight="600"
                  fill={colors[box.status]}
                  stroke="white"
                  strokeWidth={fontSize / 7}
                  paintOrder="stroke"
                >
                  {box.layer === 'truth' ? '标注' : '预测'}
                  {' · '}
                  {label(box)}
                </text>
              </g>
            ))}
          </svg>
        </div>
      </>
    )
  }
})
