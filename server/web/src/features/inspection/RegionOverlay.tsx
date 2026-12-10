import { entries, state, view } from '../../lib/viewModel'
import { partLabel, type Box, type Model, type Rect, type Regions } from './types'

type Props = {
  regions: Regions
  drawable: boolean
  boxes?: Box[]
  models?: Model[]
  matches?: { region: Rect; passed: boolean; name: string }[]
  label: string
} & { onDraw?: (...args: [Rect]) => void }
export default view<Props>((props) => {
  const start = state<{ x: number; y: number }>(),
    drawing = state<Rect>()
  function point(e: PointerEvent | React.PointerEvent) {
    const b = (e.currentTarget as SVGSVGElement).getBoundingClientRect()
    return {
      x: Math.max(0, Math.min(1, (e.clientX - b.left) / b.width)),
      y: Math.max(0, Math.min(1, (e.clientY - b.top) / b.height)),
    }
  }
  function begin(e: PointerEvent | React.PointerEvent) {
    if (!props.drawable || e.button !== 0) return
    start.value = point(e)
    ;(e.currentTarget as SVGSVGElement).setPointerCapture(e.pointerId)
  }
  function move(e: PointerEvent | React.PointerEvent) {
    if (!start.value) return
    const p = point(e),
      s = start.value
    drawing.value = {
      x: Math.min(p.x, s.x),
      y: Math.min(p.y, s.y),
      width: Math.abs(p.x - s.x),
      height: Math.abs(p.y - s.y),
    }
  }
  function end(e: PointerEvent | React.PointerEvent) {
    if (!start.value) return
    move(e)
    if (drawing.value && drawing.value.width > 0.005 && drawing.value.height > 0.005)
      props.onDraw?.(drawing.value)
    cancel()
  }
  function cancel() {
    start.value = undefined
    drawing.value = undefined
  }
  function size(r: Rect) {
    return { x: r.x * 1000, y: r.y * 1000, width: r.width * 1000, height: r.height * 1000 }
  }
  const bindings = { drawing }
  return () => {
    const drawing = bindings.drawing.value
    const { label, drawable, regions, boxes, matches } = props
    return (
      <>
        <svg
          style={{
            position: 'absolute',
            inset: 0,
            width: '100%',
            height: '100%',
            touchAction: 'none',
            pointerEvents: drawable ? 'auto' : 'none',
          }}
          viewBox="0 0 1000 1000"
          preserveAspectRatio="none"
          aria-label={label}
          onPointerDown={begin}
          onPointerMove={move}
          onPointerUp={end}
          onPointerCancel={cancel}
        >
          {entries(regions ?? {}).map(([name, r]) => (
            <rect
              key={name}
              {...size(r)}
              fill="#398bdc20"
              stroke="#6ab6ff"
              strokeDasharray={drawable ? undefined : '5 4'}
            >
              <title>{name}</title>
            </rect>
          ))}
          {(boxes ?? []).map((b, i) => (
            <rect
              key={i}
              {...size(b)}
              fill="none"
              stroke={b.counted ? '#45d899' : '#b7bec3'}
              strokeDasharray={b.counted ? undefined : '4 3'}
            >
              <title>
                {b.category}
                {' · '}
                {Math.round(b.confidence * 100)}
                {'% · '}
                {b.counted ? '计入判断' : '未计入'}
              </title>
            </rect>
          ))}
          {(matches ?? []).map((m, index) => (
            <rect
              key={index}
              {...size(m.region)}
              fill="none"
              stroke={m.passed ? '#62e5ac' : '#ff8c78'}
            >
              <title>
                {m.name}
                {' · 匹配位置'}
              </title>
            </rect>
          ))}
          {drawing ? <rect {...size(drawing)} fill="#398bdc35" stroke="white" /> : null}
        </svg>
        {(boxes ?? []).map((b, index) => {
          const name = partLabel(
            props.models?.find((m) => m.id === b.model_id),
            b.category,
          )
          return (
            <span
              className="trial-box-label"
              key={index}
              title={name}
              style={{
                [b.x > 0.5 ? 'right' : 'left']:
                  (b.x > 0.5 ? Math.max(0, 1 - b.x - b.width) : b.x) * 100 + '%',
                top: b.y * 100 + '%',
                transform: b.y > 0.12 ? 'translateY(-100%)' : undefined,
              }}
            >
              {name}
            </span>
          )
        })}
      </>
    )
  }
})
