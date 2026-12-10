import { Graph } from '@antv/x6'
import { Button, Card, Empty, Flex, Space, Typography, theme } from 'antd'
import { Focus, GripVertical, Minus, Plus, Trash2 } from 'lucide-react'
import { observer } from 'mobx-react-lite'
import { type Ref, useImperativeHandle, useLayoutEffect, useRef, useState } from 'react'
import { type Mode, type Model, modes, operators, type Result } from './types'
import {
  accepts,
  blocks,
  canLink,
  type InspectorNode,
  type Issue,
  type Kind,
  kinds,
  linkId,
  makeNode,
  type Point,
  type Workflow,
} from './workflow'
import './inspection.css'

type Props = {
  graph: Workflow
  selected: string
  mode: Mode
  models: Model[]
  issues: Issue[]
  results?: Result
  onSelect: (id: string) => void
  onChange: (graph: Workflow) => void
  ref?: Ref<{ focus: (id: string) => void }>
}
type Picker = { point: Point; screen: Point; anchor: string; from: boolean; kinds: Kind[] }
const width = 184,
  height = 62
const dragType = 'application/x-ivistek-node'
function describe(n: InspectorNode, mode: Mode, models: Model[]) {
  switch (n.kind) {
    case 'detect':
      return models.find((m) => m.id === n.model_id)?.name || '选择模型版本'
    case 'reference':
      return n.sample ? '相似度 ≥ ' + n.min_similarity + '%' : '等待标定样图'
    case 'count':
      return (n.category || '目标数量') + ' · ' + operators[n.operator] + ' ' + n.expected
    case 'kit':
      return n.parts.length ? n.parts.length + ' 种必检零件' : '选择必检零件'
    case 'input':
      return modes[mode]
    case 'hold':
      return '确认后保持到本件结束'
    case 'all':
      return '所有输入同时通过'
    case 'any':
      return '任一输入通过'
    case 'output':
      return '汇总工件判定'
  }
}
function fit(view: Graph) {
  if (view.getNodes().length) view.zoomToFit({ padding: 32, maxScale: 1.1 })
}
function oriented(source: string, port: string, target: string) {
  return port === 'out' ? { source, target } : { source: target, target: source }
}
export default observer(function WorkflowCanvas({
  graph,
  selected,
  mode,
  models,
  issues,
  results,
  onSelect,
  onChange,
  ref,
}: Props) {
  const { token } = theme.useToken()
  const host = useRef<HTMLDivElement>(null),
    surface = useRef<HTMLDivElement>(null)
  const canvas = useRef<Graph | null>(null)
  const initialLayout = useRef(true)
  const [picker, setPicker] = useState<Picker>(),
    [activeEdge, setEdge] = useState(''),
    [zoom, setZoom] = useState(1)
  function unavailable(kind: Kind) {
    if (kind === 'hold' && mode !== 'continuous') return '仅连续检测可用'
    if ((kind === 'input' || kind === 'output') && graph.nodes.some((n) => n.kind === kind))
      return '已在画布中'
    return ''
  }
  function select(id: string) {
    setPicker(undefined)
    setEdge('')
    onSelect(id)
  }
  function add(kind: Kind, point?: Point, anchor?: Picker) {
    if (unavailable(kind) || !host.current || !canvas.current) return
    const box = host.current.getBoundingClientRect()
    const at = point ?? canvas.current.clientToLocal(box.x + box.width / 2, box.y + box.height / 2)
    const pos = { x: Math.round(at.x - width / 2), y: Math.round(at.y - height / 2) }
    if (!point) {
      const gap = 18
      const column = graph.nodes
        .filter((n) => Math.abs(n.x - pos.x) < width + gap)
        .sort((a, b) => a.y - b.y)
      for (const n of column) {
        if (Math.abs(n.y - pos.y) < height + gap) pos.y = Math.ceil(n.y + height + gap)
      }
      const bottom = canvas.current.clientToLocal(box.x, box.bottom).y
      if (pos.y + height + gap > bottom)
        canvas.current.centerPoint(pos.x + width / 2, pos.y + height / 2)
    }
    const n = makeNode(kind, pos)
    const next = { ...graph, nodes: [...graph.nodes, n], edges: [...graph.edges] }
    if (anchor) {
      const edge = oriented(anchor.anchor, anchor.from ? 'out' : 'in', n.id)
      if (!canLink(next, edge)) return
      next.edges.push(edge)
    }
    onChange(next)
    select(n.id)
  }
  function release(anchor: string, from: boolean, point: Point, client: Point) {
    const el = host.current
    const hit = document.elementFromPoint(client.x, client.y)
    if (!el || !hit || !el.contains(hit) || hit.closest('.x6-node,[data-canvas-overlay]')) return
    const n = graph.nodes.find((n) => n.id === anchor)
    if (
      !n ||
      (!from &&
        graph.edges.some((e) => e.target === anchor) &&
        !['all', 'any', 'output'].includes(n.kind))
    )
      return
    const choices = kinds.filter(
      (k) => !unavailable(k) && (from ? accepts(n.kind, k) : accepts(k, n.kind)),
    )
    const box = el.getBoundingClientRect()
    if (choices.length)
      setPicker({
        anchor,
        from,
        point,
        kinds: choices,
        screen: {
          x: Math.max(4, Math.min(box.width - 166, client.x - box.x + 6)),
          y: Math.max(4, Math.min(box.height - 44 - choices.length * 32, client.y - box.y + 6)),
        },
      })
  }
  function remove() {
    if (activeEdge)
      onChange({ ...graph, edges: graph.edges.filter((e) => linkId(e) !== activeEdge) })
    else if (selected)
      onChange({
        ...graph,
        nodes: graph.nodes.filter((n) => n.id !== selected),
        edges: graph.edges.filter((e) => e.source !== selected && e.target !== selected),
      })
    select('')
  }
  const current = useRef({ graph, onChange, select, release })
  useLayoutEffect(() => {
    current.current = { graph, onChange, select, release }
  })
  useImperativeHandle(
    ref,
    () => ({
      focus(id) {
        const view = canvas.current,
          cell = view?.getCellById(id)
        if (view && cell) {
          view.zoomTo(1)
          view.centerCell(cell)
        }
      },
    }),
    [],
  )
  useLayoutEffect(() => {
    const container = surface.current!
    const view = new Graph({
      container,
      async: false,
      autoResize: true,
      grid: { size: 16, visible: true, type: 'dot', args: { color: '#c7cfda', thickness: 1 } },
      scaling: { min: 0.12, max: 2 },
      panning: true,
      mousewheel: { enabled: true, modifiers: ['ctrl', 'meta'], minScale: 0.12, maxScale: 2 },
      interacting: { edgeMovable: false, arrowheadMovable: false, vertexAddable: false },
      connecting: {
        allowLoop: false,
        allowEdge: false,
        allowNode: false,
        allowBlank: true,
        snap: { radius: 12 },
        validateConnection({ sourceCell, targetCell, sourcePort, targetPort }) {
          return (
            !!sourceCell &&
            !!targetCell &&
            !!sourcePort &&
            !!targetPort &&
            sourcePort !== targetPort &&
            canLink(current.current.graph, oriented(sourceCell.id, sourcePort, targetCell.id))
          )
        },
        createEdge() {
          return this.createEdge({
            data: { draft: true },
            attrs: {
              line: {
                stroke: '#1677ff',
                strokeDasharray: '4 3',
                strokeWidth: 2,
                targetMarker: 'classic',
              },
            },
          })
        },
      },
    })
    initialLayout.current = true
    canvas.current = view
    view.on('scale', ({ sx }) => setZoom(sx))
    view.on('blank:click', () => current.current.select(''))
    view.on('node:click', ({ node }) => current.current.select(node.id))
    view.on('edge:click', ({ edge }) => {
      current.current.select('')
      setEdge(edge.id)
    })
    view.on('node:moved', ({ node }) => {
      const { graph, onChange } = current.current
      onChange({
        ...graph,
        nodes: graph.nodes.map((n) => (n.id === node.id ? { ...n, ...node.position() } : n)),
      })
    })
    view.on('edge:mouseup', ({ edge, e }) => {
      if (!edge.getData()?.draft) return
      const anchor = edge.getSourceCellId(),
        port = edge.getSourcePortId()
      const end = edge.getTargetCellId()
      const { graph, onChange, release } = current.current
      view.removeCell(edge)
      if (!anchor || !port) return
      if (end) {
        const link = oriented(anchor, port, end)
        if (canLink(graph, link)) onChange({ ...graph, edges: [...graph.edges, link] })
      } else
        release(anchor, port === 'out', view.clientToLocal(e.clientX, e.clientY), {
          x: e.clientX,
          y: e.clientY,
        })
    })
    return () => {
      canvas.current = null
      view.dispose()
    }
  }, [])
  const colors = {
    blue: token.colorPrimary,
    purple: token.purple,
    green: token.colorSuccess,
    amber: token.colorWarning,
  }
  const nodes = graph.nodes.map((n) => ({
    id: n.id,
    kind: n.kind,
    x: n.x,
    y: n.y,
    title: n.name,
    detail: describe(n, mode, models),
    invalid: issues.some((i) => i.node === n.id),
    passed: results?.items?.find((i) => i.node_id === n.id)?.passed,
  }))
  const links = graph.edges.map((e) => ({ source: e.source, target: e.target }))
  useLayoutEffect(() => {
    const view = canvas.current!
    const live = new Set([...nodes.map((n) => n.id), ...links.map(linkId)])
    const previous = view.getNodes()
    const reset =
      nodes.length > 0 &&
      (initialLayout.current || (previous.length > 0 && !previous.some((n) => live.has(n.id))))
    initialLayout.current = false
    for (const cell of view.getCells())
      if (!cell.getData()?.draft && !live.has(cell.id)) view.removeCell(cell)
    for (const n of nodes) {
      const accent = colors[blocks[n.kind].color]
      let cell = view.getCellById(n.id)
      if (!cell) {
        const port = (name: string) => ({
          position: name === 'out' ? 'bottom' : 'top',
          attrs: {
            circle: {
              r: 5,
              magnet: true,
              stroke: token.colorPrimary,
              strokeWidth: 1.6,
              fill: token.colorBgContainer,
              class: name === 'out' ? 'source' : 'target',
              style: { cursor: 'crosshair' },
            },
          },
        })
        cell = view.addNode({
          id: n.id,
          x: n.x,
          y: n.y,
          width,
          height,
          zIndex: 2,
          markup: [
            { tagName: 'rect', selector: 'body' },
            { tagName: 'rect', selector: 'stripe' },
            { tagName: 'text', selector: 'title' },
            { tagName: 'text', selector: 'detail' },
          ],
          ports: {
            groups: { in: port('in'), out: port('out') },
            items: [
              ...(n.kind === 'input' ? [] : [{ id: 'in', group: 'in' }]),
              ...(n.kind === 'output' ? [] : [{ id: 'out', group: 'out' }]),
            ],
          },
        })
      }
      if (!cell.isNode()) continue
      const p = cell.position()
      if (p.x !== n.x || p.y !== n.y) cell.position(n.x, n.y)
      const border =
        n.invalid || n.passed === false
          ? token.colorError
          : n.passed
            ? token.colorSuccess
            : token.colorBorder
      const label = {
        refX: 0,
        refY: 0,
        fontFamily: token.fontFamily,
        textAnchor: 'start',
        textVerticalAnchor: 'middle',
        x: 17,
        pointerEvents: 'none',
      }
      cell.attr({
        root: { 'data-node': n.id, 'data-kind': n.kind, 'aria-label': n.title },
        body: {
          refWidth: '100%',
          refHeight: '100%',
          rx: 9,
          ry: 9,
          fill: token.colorBgContainer,
          stroke: n.id === selected ? token.colorPrimary : border,
          strokeWidth: n.id === selected ? 2 : 1.2,
        },
        stripe: {
          x: 1,
          y: 13,
          width: 4,
          stroke: 'none',
          height: 36,
          rx: 2,
          fill: n.invalid || n.passed !== undefined ? border : accent,
        },
        title: {
          ...label,
          y: 22,
          fontSize: 14,
          fontWeight: 600,
          fill: token.colorText,
          textWrap: { text: n.title, width: width - 29, height: 20, ellipsis: true },
        },
        detail: {
          ...label,
          y: 43,
          fontSize: 12,
          fill: token.colorTextSecondary,
          textWrap: { text: n.detail, width: width - 29, height: 16, ellipsis: true },
        },
      })
    }
    for (const e of links) {
      const id = linkId(e)
      const edge =
        view.getCellById(id) ??
        view.addEdge({
          id,
          source: { cell: e.source, port: 'out' },
          target: { cell: e.target, port: 'in' },
          zIndex: 1,
          connector: 'smooth',
        })
      edge.attr('line', {
        stroke: activeEdge === id ? token.colorPrimary : token.colorTextTertiary,
        strokeWidth: activeEdge === id ? 3 : 1.8,
        targetMarker: { name: 'block', width: 7, height: 6 },
        'data-workflow-edge': id,
      })
    }
    if (reset) fit(view)
  })
  return (
    <>
      <Card size="small" title="节点库" className="inspection-palette" aria-label="节点库">
        {['输入与输出', '视觉检测', '判断逻辑'].map((group) => (
          <Flex vertical gap={2} key={group}>
            <Typography.Text type="secondary">{group}</Typography.Text>
            {kinds
              .filter((k) => blocks[k].group === group)
              .map((k) => {
                const Icon = blocks[k].icon
                const reason = unavailable(k)
                return (
                  <Button
                    type="text"
                    key={k}
                    disabled={!!reason}
                    aria-label={blocks[k].label}
                    draggable={!reason}
                    onDragStart={(e) => {
                      e.dataTransfer.setData(dragType, k)
                      e.dataTransfer.effectAllowed = 'copy'
                    }}
                    onClick={() => add(k)}
                  >
                    <Icon size={16} color={colors[blocks[k].color]} />
                    <span className="inspection-node-caption">
                      {blocks[k].label}
                      {reason && <small>{reason}</small>}
                    </span>
                    {!reason && <GripVertical size={13} />}
                  </Button>
                )
              })}
          </Flex>
        ))}
      </Card>
      <div
        ref={host}
        className="inspection-board"
        aria-label="工作流画布"
        tabIndex={0}
        onPointerDownCapture={(e) => {
          if (!(e.target as Element).closest('[data-canvas-overlay]')) {
            host.current?.focus({ preventScroll: true })
            setPicker(undefined)
          }
        }}
        onDragOver={(e) => e.preventDefault()}
        onDrop={(e) => {
          e.preventDefault()
          const kind = e.dataTransfer.getData(dragType) as Kind
          if (kinds.includes(kind)) add(kind, canvas.current?.clientToLocal(e.clientX, e.clientY))
        }}
        onKeyDown={(e) => {
          if (e.key === 'Escape') setPicker(undefined)
          if (['Delete', 'Backspace'].includes(e.key)) {
            e.preventDefault()
            remove()
          }
        }}
      >
        <div className="inspection-surface" ref={surface} />
        {!nodes.length && (
          <Empty
            className="inspection-board-empty"
            image={Empty.PRESENTED_IMAGE_SIMPLE}
            description="从左侧拖入节点，开始编排检测流程"
          />
        )}
        <Space.Compact className="inspection-zoom" data-canvas-overlay="" aria-label="画布视图">
          <Button
            aria-label="缩小画布"
            icon={<Minus size={15} />}
            onClick={() => canvas.current?.zoom(-0.1)}
          />
          <Button title="恢复原始比例" onClick={() => canvas.current?.zoomTo(1)}>
            {Math.round(zoom * 100)}%
          </Button>
          <Button
            aria-label="放大画布"
            icon={<Plus size={15} />}
            onClick={() => canvas.current?.zoom(0.1)}
          />
          <Button
            aria-label="适应画布"
            icon={<Focus size={16} />}
            onClick={() => canvas.current && fit(canvas.current)}
          />
          {activeEdge && (
            <Button danger aria-label="删除连线" icon={<Trash2 size={15} />} onClick={remove} />
          )}
        </Space.Compact>
        {picker && (
          <Card
            size="small"
            title="连接新节点"
            className="inspection-picker"
            style={{ left: picker.screen.x, top: picker.screen.y }}
            role="menu"
            aria-label="连接新节点"
            data-canvas-overlay=""
          >
            {picker.kinds.map((k) => {
              const Icon = blocks[k].icon
              return (
                <Button
                  key={k}
                  type="text"
                  block
                  role="menuitem"
                  icon={<Icon size={15} />}
                  onClick={() => add(k, picker.point, picker)}
                >
                  {blocks[k].label}
                </Button>
              )
            })}
          </Card>
        )}
      </div>
    </>
  )
})
