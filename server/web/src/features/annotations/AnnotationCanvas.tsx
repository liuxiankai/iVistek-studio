import { Flex } from 'antd'
import { Hand, MousePointer2, Scan, SquareDashedMousePointer, ZoomIn, ZoomOut } from 'lucide-react'
import { ActionButton } from '../../components/controls'
import {
  afterMount,
  afterPaint,
  derive,
  observe,
  onDispose,
  state,
  view,
} from '../../lib/viewModel'
import { type Category, categoryLabel } from '../projects/api'
import type { Box } from './api'
import DrawCategoryPicker from './DrawCategoryPicker'
const corners = ['nw', 'n', 'ne', 'e', 'se', 's', 'sw', 'w'] as const
type Corner = (typeof corners)[number]
type Gesture = {
  type: 'draw' | 'move' | 'resize' | 'pan'
  id: number
  start: { x: number; y: number }
  boxes: Box[]
  target: string
  corner?: Corner
  pan: { x: number; y: number }
}
type Props = {
  src: string
  width: number
  height: number
  boxes: Box[]
  categories: Pick<Category, 'id' | 'name' | 'description' | 'color'>[]
  category: string
  selected: string
  readonly: boolean
  contextBoxes?: Box[]
  candidateStyle?: boolean
  allowDraw?: boolean
} & {
  onChange?: (...args: [boxes: Box[]]) => void
  onSelect?: (...args: [id: string]) => void
  onInteraction?: (...args: [active: boolean]) => void
  onCategory?: (...args: [id: string]) => void
  handle?: (value: { fit: () => void } | null) => void
}
export default view<Props>((input) => {
  const defaults = { allowDraw: true, contextBoxes: [] }
  const props = new Proxy(input, {
    get(target, key) {
      return Reflect.get(target, key) ?? Reflect.get(defaults, key)
    },
  }) as typeof input & Required<Pick<Props, keyof typeof defaults>>
  const host = state<HTMLElement>(),
    svg = state<SVGSVGElement>()
  const size = state({ width: 1, height: 1 }),
    zoom = state(1),
    pan = state({ x: 0, y: 0 })
  const ready = state(false),
    failed = state(false),
    tool = state<'select' | 'draw' | 'pan'>(props.allowDraw === false ? 'select' : 'draw')
  const space = state(false),
    preview = state<Box[] | null>(null)
  const display = derive(() => preview.value ?? props.boxes)
  const scale = derive(
    () =>
      Math.min((size.value.width - 40) / props.width, (size.value.height - 40) / props.height) *
      zoom.value,
  )
  const ox = derive(() => (size.value.width - props.width * scale.value) / 2 + pan.value.x)
  const oy = derive(() => (size.value.height - props.height * scale.value) / 2 + pan.value.y)
  const picker = state<{ id: string; x: number; y: number } | null>(null)
  function closePicker() {
    picker.value = null
  }
  function chooseCategory(id: string) {
    if (
      !props.readonly &&
      picker.value?.id === props.selected &&
      props.boxes.some((box) => box.id === picker.value?.id)
    )
      props.onCategory?.(id)
    closePicker()
    svg.value?.focus({ preventScroll: true })
  }
  let gesture: Gesture | null = null
  let observer: ResizeObserver | undefined
  const color = (id: string) => props.categories.find((c) => c.id === id)?.color ?? '#3468db'
  const label = (id: string) => {
    const category = props.categories.find((c) => c.id === id)
    return category ? categoryLabel(category) : '未知类别'
  }
  const clamp = (n: number, min = 0, max = 1) => Math.max(min, Math.min(max, n))
  function point(event: PointerEvent | React.PointerEvent | WheelEvent | React.WheelEvent) {
    const rect = svg.value!.getBoundingClientRect()
    return {
      x: (event.clientX - rect.left - ox.value) / scale.value / props.width,
      y: (event.clientY - rect.top - oy.value) / scale.value / props.height,
    }
  }
  function begin(event: PointerEvent | React.PointerEvent, target = '', corner?: Corner) {
    closePicker()
    if (!ready.value || gesture || ![0, 1].includes(event.button)) return
    const isPan = space.value || tool.value === 'pan' || event.button === 1
    const type = isPan
      ? 'pan'
      : corner
        ? 'resize'
        : tool.value === 'draw'
          ? 'draw'
          : target
            ? 'move'
            : null
    if (!type || (!isPan && props.readonly)) {
      props.onSelect?.(target)
      return
    }
    if (type === 'draw' && (!props.category || props.allowDraw === false)) return
    const start = point(event)
    if (!isPan && (start.x < 0 || start.y < 0 || start.x > 1 || start.y > 1)) return
    event.preventDefault()
    svg.value?.focus()
    svg.value?.setPointerCapture(event.pointerId)
    gesture = {
      type,
      id: event.pointerId,
      start,
      target,
      corner,
      boxes: props.boxes.map((box) => ({ ...box })),
      pan: { x: event.clientX, y: event.clientY },
    }
    props.onInteraction?.(true)
    if (type === 'draw') {
      const box: Box = {
        id: crypto.randomUUID().replaceAll('-', ''),
        category_id: props.category,
        kind: 'bbox',
        x: start.x,
        y: start.y,
        width: 0,
        height: 0,
      }
      gesture.target = box.id
      gesture.boxes.push(box)
    }
    if (!isPan) {
      preview.value = gesture.boxes.map((box) => ({ ...box }))
      props.onSelect?.(gesture.target)
    }
  }
  function move(event: PointerEvent | React.PointerEvent) {
    if (!gesture || gesture.id !== event.pointerId) return
    if (gesture.type === 'pan') {
      pan.value = {
        x: pan.value.x + event.clientX - gesture.pan.x,
        y: pan.value.y + event.clientY - gesture.pan.y,
      }
      gesture.pan = { x: event.clientX, y: event.clientY }
      return
    }
    const current = point(event)
    const original = gesture.boxes.find((box) => box.id === gesture!.target)!
    const box = { ...original }
    if (gesture.type === 'draw') {
      box.x = Math.min(gesture.start.x, clamp(current.x))
      box.y = Math.min(gesture.start.y, clamp(current.y))
      box.width = Math.abs(clamp(current.x) - gesture.start.x)
      box.height = Math.abs(clamp(current.y) - gesture.start.y)
    } else if (gesture.type === 'move') {
      box.x = clamp(original.x + current.x - gesture.start.x, 0, 1 - box.width)
      box.y = clamp(original.y + current.y - gesture.start.y, 0, 1 - box.height)
    } else {
      const right = original.x + original.width,
        bottom = original.y + original.height
      const minW = 1 / props.width,
        minH = 1 / props.height
      if (gesture.corner!.includes('w')) {
        box.x = clamp(current.x, 0, right - minW)
        box.width = right - box.x
      } else if (gesture.corner!.includes('e'))
        box.width = clamp(current.x, original.x + minW, 1) - original.x
      if (gesture.corner!.includes('n')) {
        box.y = clamp(current.y, 0, bottom - minH)
        box.height = bottom - box.y
      } else if (gesture.corner!.includes('s'))
        box.height = clamp(current.y, original.y + minH, 1) - original.y
    }
    preview.value = gesture.boxes.map((item) => (item.id === box.id ? box : { ...item }))
  }
  function finish(event?: PointerEvent | React.PointerEvent, cancel = false) {
    if (!gesture) return
    if (event && event.pointerId !== gesture.id) return
    const current = gesture
    gesture = null
    if (svg.value?.hasPointerCapture(current.id)) svg.value.releasePointerCapture(current.id)
    if (!cancel && current.type !== 'pan' && preview.value) {
      const result = preview.value.filter(
        (box) => box.width * props.width >= 1 && box.height * props.height >= 1,
      )
      if (JSON.stringify(result) !== JSON.stringify(props.boxes)) props.onChange?.(result)
      if (current.type === 'draw' && event && result.some((box) => box.id === current.target)) {
        const anchor = { id: current.target, x: event.clientX, y: event.clientY }
        void afterPaint(() => {
          if (
            !props.readonly &&
            props.selected === anchor.id &&
            props.boxes.some((box) => box.id === anchor.id)
          )
            picker.value = anchor
        })
      }
    }
    preview.value = null
    props.onInteraction?.(false)
  }
  function fit() {
    if (gesture) return
    zoom.value = 1
    pan.value = { x: 0, y: 0 }
  }
  function magnify(factor: number) {
    if (!gesture) zoom.value = clamp(zoom.value * factor, 0.25, 12)
  }
  function wheel(event: WheelEvent | React.WheelEvent) {
    closePicker()
    if (gesture) return
    const before = point(event)
    const oldScale = scale.value
    zoom.value = clamp(zoom.value * Math.exp(-event.deltaY * 0.001), 0.25, 12)
    pan.value = {
      x: pan.value.x + (before.x - 0.5) * props.width * (oldScale - scale.value),
      y: pan.value.y + (before.y - 0.5) * props.height * (oldScale - scale.value),
    }
  }
  function key(event: KeyboardEvent | React.KeyboardEvent) {
    if (
      (event.target as HTMLElement)?.closest(
        'input,textarea,select,[contenteditable="true"],[role="dialog"]',
      )
    )
      return
    if (event.code === 'Space') {
      event.preventDefault()
      space.value = event.type === 'keydown'
    }
    if (event.type !== 'keydown' || event.ctrlKey || event.metaKey || event.altKey) return
    if (event.key.toLowerCase() === 'v') tool.value = 'select'
    if (event.key.toLowerCase() === 'b' && props.allowDraw !== false) tool.value = 'draw'
    if (event.key.toLowerCase() === 'h') tool.value = 'pan'
    if (event.key === 'Escape') finish(undefined, true)
  }
  function blur() {
    closePicker()
    space.value = false
    finish(undefined, true)
  }
  observe(
    () => props.src,
    () => {
      closePicker()
      ready.value = false
      failed.value = false
      finish(undefined, true)
      fit()
    },
  )
  observe(
    () => [props.readonly, props.selected, props.boxes.some((box) => box.id === picker.value?.id)],
    () => {
      if (
        props.readonly ||
        props.selected !== picker.value?.id ||
        !props.boxes.some((box) => box.id === picker.value?.id)
      )
        closePicker()
    },
  )
  afterMount(() => {
    observer = new ResizeObserver((entries) => {
      const rect = entries[0]!.contentRect
      size.value = { width: rect.width, height: rect.height }
    })
    observer.observe(host.value!)
    window.addEventListener('keydown', key)
    window.addEventListener('keyup', key)
    window.addEventListener('blur', blur)
  })
  onDispose(() => {
    observer?.disconnect()
    window.removeEventListener('keydown', key)
    window.removeEventListener('keyup', key)
    window.removeEventListener('blur', blur)
  })
  props.handle?.({ fit })
  const bindings = {
    tool,
    pan,
    zoom,
    host,
    space,
    svg,
    size,
    scale,
    ox,
    oy,
    ready,
    failed,
    display,
    picker,
  }
  return () => {
    const tool = bindings.tool.value

    const zoom = bindings.zoom.value

    const size = bindings.size.value
    const scale = bindings.scale.value
    const ox = bindings.ox.value
    const oy = bindings.oy.value
    const ready = bindings.ready.value
    const failed = bindings.failed.value
    const display = bindings.display.value
    const picker = bindings.picker.value
    const {
      category,
      readonly,
      allowDraw,
      width,
      height,
      src,
      contextBoxes,
      selected,
      candidateStyle,
      categories,
      boxes,
    } = props
    return (
      <>
        <div>
          <Flex wrap gap="small" align="center">
            <Flex wrap gap="small" align="center" role="group" aria-label="画布工具">
              <ActionButton
                size="small"
                type={tool === 'select' ? 'primary' : 'default'}
                secondary={tool === 'select'}
                title="选择 / 移动（V）"
                aria-label="选择工具"
                onClick={() => {
                  bindings.tool.value = 'select'
                }}
              >
                <MousePointer2 size={16} />
                <span>{'选择'}</span>
              </ActionButton>
              <ActionButton
                size="small"
                type={tool === 'draw' ? 'primary' : 'default'}
                secondary={tool === 'draw'}
                disabled={readonly || !category || allowDraw === false}
                title="矩形标注（B）"
                aria-label="画框工具"
                onClick={() => {
                  bindings.tool.value = 'draw'
                }}
              >
                <SquareDashedMousePointer size={16} />
                <span>{'画框'}</span>
              </ActionButton>
              <ActionButton
                size="small"
                type={tool === 'pan' ? 'primary' : 'default'}
                secondary={tool === 'pan'}
                title="平移（H / 按住空格）"
                aria-label="平移工具"
                onClick={() => {
                  bindings.tool.value = 'pan'
                }}
              >
                <Hand size={16} />
                <span>{'平移'}</span>
              </ActionButton>
            </Flex>
            <span />
            <ActionButton
              size="small"
              aria-label="缩小画面"
              onClick={() => {
                magnify(0.8)
              }}
            >
              <ZoomOut size={15} />
            </ActionButton>
            <span>
              {Math.round(zoom * 100)}
              {'%'}
            </span>
            <ActionButton
              size="small"
              aria-label="放大画面"
              onClick={() => {
                magnify(1.25)
              }}
            >
              <ZoomIn size={15} />
            </ActionButton>
            <ActionButton size="small" aria-label="适应画布" onClick={fit}>
              <Scan size={15} />
            </ActionButton>
          </Flex>
          <div
            ref={bindings.host.bind}
            style={{
              position: 'relative',
              height: 'clamp(240px,calc(100dvh - 320px),1400px)',
              overflow: 'hidden',
            }}
          >
            <svg
              width="100%"
              height="100%"
              style={{ touchAction: 'none', userSelect: 'none' }}
              ref={bindings.svg.bind}
              tabIndex={0}
              role="img"
              aria-label="标注画布"
              viewBox={`0 0 ${size.width} ${size.height}`}
              onPointerDown={(event) => {
                begin(event)
              }}
              onPointerMove={move}
              onPointerUp={(event) => {
                finish(event)
              }}
              onPointerCancel={(event) => {
                finish(event, true)
              }}
              onLostPointerCapture={(event) => {
                finish(event, true)
              }}
              onWheel={(event) => {
                event.preventDefault()
                wheel(event)
              }}
              onContextMenu={(event) => {
                event.preventDefault()
              }}
            >
              <g transform={`translate(${ox} ${oy}) scale(${scale})`}>
                <image
                  key={src}
                  href={src}
                  width={width}
                  height={height}
                  onLoad={() => {
                    bindings.ready.value = true
                  }}
                  onError={() => {
                    bindings.failed.value = true
                  }}
                />
                {ready ? (
                  <>
                    {(contextBoxes ?? []).map((box) => (
                      <g key={`context-${box.id}`} pointerEvents="none">
                        <rect
                          x={box.x * width}
                          y={box.y * height}
                          width={box.width * width}
                          height={box.height * height}
                          fill="none"
                          stroke="#94a3b8"
                          strokeWidth="1.5"
                          vectorEffect="non-scaling-stroke"
                        />
                        <text
                          x={box.x * width}
                          y={Math.max(14 / scale, box.y * height - 5 / scale)}
                          fontSize={12 / scale}
                          fill="#64748b"
                          stroke="white"
                          strokeWidth={3 / scale}
                          paintOrder="stroke"
                        >
                          {label(box.category_id)}
                          {' · 已有 '}
                        </text>
                      </g>
                    ))}
                    {(display ?? []).map((box) => (
                      <g
                        key={box.id}
                        data-box-id={box.id}
                        onPointerDown={(event) => {
                          event.stopPropagation()
                          begin(event, box.id)
                        }}
                      >
                        <rect
                          x={box.x * width}
                          y={box.y * height}
                          width={box.width * width}
                          height={box.height * height}
                          fill={color(box.category_id)}
                          fillOpacity={box.id === selected ? 0.15 : 0.05}
                          stroke={color(box.category_id)}
                          strokeDasharray={candidateStyle ? '6 3' : undefined}
                          strokeWidth={box.id === selected ? 2.5 : 1.5}
                          vectorEffect="non-scaling-stroke"
                        />
                        <text
                          x={box.x * width + 3 / scale}
                          y={Math.max(14 / scale, box.y * height - 5 / scale)}
                          fontSize={12 / scale}
                          fill={color(box.category_id)}
                          stroke="white"
                          strokeWidth={3 / scale}
                          paintOrder="stroke"
                          pointerEvents="none"
                        >
                          {label(box.category_id)}
                        </text>
                        {box.id === selected && !readonly ? (
                          <>
                            {(corners ?? []).map((corner) => (
                              <rect
                                key={corner}
                                data-handle={corner}
                                x={
                                  (box.x +
                                    (corner.includes('e')
                                      ? box.width
                                      : corner.includes('w')
                                        ? 0
                                        : box.width / 2)) *
                                    width -
                                  4 / scale
                                }
                                y={
                                  (box.y +
                                    (corner.includes('s')
                                      ? box.height
                                      : corner.includes('n')
                                        ? 0
                                        : box.height / 2)) *
                                    height -
                                  4 / scale
                                }
                                width={8 / scale}
                                height={8 / scale}
                                fill="white"
                                stroke={color(box.category_id)}
                                strokeWidth={1 / scale}
                                onPointerDown={(event) => {
                                  event.stopPropagation()
                                  begin(event, box.id, corner)
                                }}
                                style={Object.assign(
                                  {},
                                  {
                                    cursor:
                                      corner === 'n' || corner === 's'
                                        ? 'ns-resize'
                                        : corner === 'e' || corner === 'w'
                                          ? 'ew-resize'
                                          : corner === 'nw' || corner === 'se'
                                            ? 'nwse-resize'
                                            : 'nesw-resize',
                                  },
                                )}
                              />
                            ))}
                          </>
                        ) : null}
                      </g>
                    ))}
                  </>
                ) : null}
              </g>
            </svg>
            {!ready ? (
              <div
                style={{
                  position: 'absolute',
                  inset: '48% 0 auto',
                  textAlign: 'center',
                  pointerEvents: 'none',
                }}
              >
                {failed ? '原图加载失败，请检查连接后重新打开。' : '正在加载原图…'}
              </div>
            ) : null}
          </div>
          {picker ? (
            <DrawCategoryPicker
              key={picker.id}
              x={picker.x}
              y={picker.y}
              categories={categories}
              selected={boxes.find((box) => box.id === picker?.id)?.category_id ?? category}
              onChoose={chooseCategory}
              onClose={closePicker}
            />
          ) : null}
          <div>
            <span>
              {width}
              {' × '}
              {height}
              {' px'}
            </span>
            <span>
              {readonly
                ? '滚轮缩放 · 空格平移'
                : allowDraw
                  ? 'B 画框 · V 选择 · 滚轮缩放 · 空格平移'
                  : 'V 选择 · 滚轮缩放 · 空格平移'}
            </span>
          </div>
        </div>
      </>
    )
  }
})
