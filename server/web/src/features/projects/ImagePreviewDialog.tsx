import { Flex, Card, Typography } from 'antd'
import {
  ChevronLeft,
  ChevronRight,
  Info,
  Pencil,
  Scan,
  Trash2,
  ZoomIn,
  ZoomOut,
} from 'lucide-react'
import AppDialog from '../../components/AppDialog'
import { ActionButton } from '../../components/controls'
import { useImageViewport } from '../../components/useImageViewport'
import { request } from '../../lib/http'
import { RouteLink } from '../../lib/navigation'
import { observe, state, view } from '../../lib/viewModel'
import { managesProject } from '../accounts/session'
import { type AnnotationDocument, annotationPath, type Box } from '../annotations/api'
import ImageReferences from './ImageReferences'
import { type DataImage, imageUrl, type Project } from './api'
import { byteLabel } from './importProgress'

type Props = {
  project: Project
  image: DataImage
  position: number
  total: number
  busy: boolean
} & {
  onClose?: (...args: []) => void
  onRemove?: (...args: []) => void
  onStep?: (...args: [offset: number]) => void
}
export default view<Props>((props) => {
  const view = state({ zoom: 1, x: 0, y: 0 })
  const { viewport, wheel, pointerDown, pointerMove, stopDrag, setZoom } = useImageViewport(view)
  const info = state(false),
    showBoxes = state(true),
    boxes = state<Box[]>([]),
    boxError = state(false),
    failed = state(false)
  observe(
    () => props.image,
    async (item, _, cleanup) => {
      setZoom(1)
      stopDrag()
      boxes.value = []
      boxError.value = false
      failed.value = false
      if (item.annotation_state !== 'completed') return
      const controller = new AbortController()
      cleanup(() => controller.abort())
      try {
        const doc = await request<AnnotationDocument>(annotationPath(props.project.id, item.id), {
          signal: controller.signal,
        })
        if (!controller.signal.aborted) boxes.value = doc.objects
      } catch {
        if (!controller.signal.aborted) boxError.value = true
      }
    },
    { immediate: true },
  )
  function step(offset: number) {
    if (!props.busy && props.position + offset >= 1 && props.position + offset <= props.total)
      props.onStep?.(offset)
  }
  function shortcut(event: KeyboardEvent | React.KeyboardEvent) {
    if (
      event.altKey ||
      event.ctrlKey ||
      event.metaKey ||
      event.shiftKey ||
      (event.target instanceof Element &&
        event.target.closest('input,textarea,[role=combobox],select'))
    )
      return
    if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
      event.preventDefault()
      step(event.key === 'ArrowLeft' ? -1 : 1)
    }
  }
  const bindings = { viewport, view, failed, showBoxes, boxes, boxError, info }
  return () => {
    const view = bindings.view.value
    const failed = bindings.failed.value

    const showBoxes = bindings.showBoxes.value
    const boxes = bindings.boxes.value
    const boxError = bindings.boxError.value
    const info = bindings.info.value

    const { image, project, position, busy, total } = props
    return (
      <>
        <AppDialog
          title={image.filename}
          wide
          onClose={() => {
            props.onClose?.()
          }}
          onKeyDown={shortcut}
        >
          <Flex wrap gap="small" align="start">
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
              style={{
                position: 'relative',
                height: '56vh',
                minWidth: 0,
                overflow: 'hidden',
                touchAction: 'none',
                flex: 1,
              }}
            >
              <div
                style={Object.assign(
                  {},
                  {
                    position: 'absolute' as const,
                    inset: 0,
                    transform: `translate(${view.x * 100}%, ${view.y * 100}%) scale(${view.zoom})`,
                  },
                )}
              >
                {!failed ? (
                  <img
                    key={image.id}
                    style={{ width: '100%', height: '100%', objectFit: 'contain' }}
                    draggable="false"
                    src={imageUrl(project.id, image.id, 'original')}
                    alt={image.filename}
                    onError={() => {
                      bindings.failed.value = true
                    }}
                  />
                ) : (
                  <span role="alert">{'原图加载失败。'}</span>
                )}
                {!failed && showBoxes && boxes.length ? (
                  <svg
                    style={{
                      position: 'absolute' as const,
                      inset: 0,
                      width: '100%',
                      height: '100%',
                      pointerEvents: 'none' as const,
                    }}
                    fill="none"
                    stroke="#55e6b3"
                    strokeWidth={2}
                    aria-label="已保存的标注框"
                    viewBox={`0 0 ${image.width} ${image.height}`}
                  >
                    {(boxes ?? []).map((box) => (
                      <rect
                        key={box.id}
                        x={box.x * image.width}
                        y={box.y * image.height}
                        width={box.width * image.width}
                        height={box.height * image.height}
                        vectorEffect="non-scaling-stroke"
                      />
                    ))}
                  </svg>
                ) : null}
              </div>
              {boxError ? <span role="alert">{'标注框加载失败'}</span> : null}
            </div>
            {info ? (
              <Card size="small" aria-label="图片信息">
                <Typography.Title level={5} style={{ marginBlock: 0 }}>
                  {'图片信息'}
                </Typography.Title>
                <dl>
                  <dt>{'尺寸'}</dt>
                  <dd>
                    {image.width}
                    {' × '}
                    {image.height}
                    {' 像素'}
                  </dd>
                  <dt>{'大小'}</dt>
                  <dd>{byteLabel(image.size_bytes)}</dd>
                  {image.source_video ? (
                    <>
                      <dt>{'来源视频'}</dt>
                      <dd>{image.source_video}</dd>
                    </>
                  ) : null}
                  {image.timestamp_seconds != null ? (
                    <>
                      <dt>{'帧时间'}</dt>
                      <dd>
                        {image.timestamp_seconds.toFixed(3)}
                        {' 秒'}
                      </dd>
                    </>
                  ) : null}
                </dl>
                <ImageReferences
                  key={image.id}
                  projectId={project.id}
                  imageId={image.id}
                  compact
                  onNavigate={() => {
                    props.onClose?.()
                  }}
                />
                {!project.archived && managesProject(project) ? (
                  <ActionButton
                    quaternary
                    type="error"
                    onClick={() => {
                      props.onRemove?.()
                    }}
                  >
                    <Trash2 size={14} />
                    {'删除图片'}
                  </ActionButton>
                ) : null}
              </Card>
            ) : null}
          </Flex>
          <Flex wrap gap="small" align="center">
            <Flex wrap gap="small" align="center">
              <ActionButton
                quaternary
                circle
                aria-label="缩小预览"
                disabled={view.zoom <= 1}
                onClick={() => {
                  setZoom(view.zoom / 1.5)
                }}
              >
                <ZoomOut size={16} />
              </ActionButton>
              <ActionButton
                quaternary
                aria-label="适应画面"
                title="适应画面"
                onClick={() => {
                  setZoom(1)
                }}
              >
                {Math.round(view.zoom * 100)}
                {'%'}
              </ActionButton>
              <ActionButton
                quaternary
                circle
                aria-label="放大预览"
                disabled={view.zoom >= 8}
                onClick={() => {
                  setZoom(view.zoom * 1.5)
                }}
              >
                <ZoomIn size={16} />
              </ActionButton>
            </Flex>
            <Flex wrap gap="small" align="center">
              <ActionButton
                quaternary
                circle
                aria-label="上一张图片"
                disabled={busy || position <= 1}
                onClick={() => {
                  step(-1)
                }}
              >
                <ChevronLeft size={18} />
              </ActionButton>
              <span>
                {position}
                {' / '}
                {total}
              </span>
              <ActionButton
                quaternary
                circle
                aria-label="下一张图片"
                disabled={busy || position >= total}
                onClick={() => {
                  step(1)
                }}
              >
                <ChevronRight size={18} />
              </ActionButton>
            </Flex>
            {image.annotation_state === 'completed' ? (
              <ActionButton
                quaternary
                aria-pressed={showBoxes}
                onClick={() => {
                  bindings.showBoxes.value = !showBoxes
                }}
              >
                <Scan size={15} />
                {'标注框'}
              </ActionButton>
            ) : null}
            <ActionButton
              quaternary
              aria-expanded={info}
              onClick={() => {
                bindings.info.value = !info
              }}
            >
              <Info size={15} />
              {'图片信息'}
            </ActionButton>
            <RouteLink
              to={{ path: `/projects/${project.id}/annotate`, query: { image: image.id } }}
            >
              {({ href, navigate }) => (
                <>
                  <ActionButton tag="a" type="primary" href={href} onClick={navigate}>
                    <Pencil size={14} />
                    {project.archived || project.access_role === 'viewer'
                      ? '查看标注'
                      : '标注这张图片'}
                  </ActionButton>
                </>
              )}
            </RouteLink>
          </Flex>
        </AppDialog>
      </>
    )
  }
})
