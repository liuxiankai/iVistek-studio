import { MediaName, Thumbnail, mediaGrid } from '../../components/MediaTile'
import {
  Alert,
  Button,
  Card,
  Checkbox,
  Divider,
  Flex,
  Input,
  Popover,
  Select,
  Skeleton,
  Space,
  Tag,
  Typography,
} from 'antd'

import { Eraser, Grid3X3, Images, LayoutGrid, MousePointer2, Trash2 } from 'lucide-react'
import AppDialog from '../../components/AppDialog'
import { useNotices } from '../../components/Notices'
import PagePagination from '../../components/PagePagination'
import { message, request } from '../../lib/http'
import { activeRoute, beforeLeave, beforeUpdate, RouteLink } from '../../lib/navigation'
import { afterMount, derive, onDispose, state, view } from '../../lib/viewModel'
import { managesProject, platformAdmin } from '../accounts/session'
import AIJobsDialog from '../ai/AIJobsDialog'
import { stateLabels } from '../annotations/api'
import { openAssistant } from '../assistant/state'
import {
  type DataImage,
  imageUrl,
  type ImportBatch,
  type Page,
  type Project,
  projectPath,
} from './api'
import ImagePreviewDialog from './ImagePreviewDialog'
import { useImageMarquee } from './useImageMarquee'
interface DeleteResult {
  deleted_ids: string[]
  already_deleted_ids: string[]
  skipped: { id: string; filename: string; reason: string }[]
}
interface ClearResult {
  cleared_ids: string[]
  skipped: { id: string; reason: string }[]
}
type Props = { project: Project } & { onChanged?: (...args: []) => void }
export default view<Props>((props) => {
  const aiImages = state<string[]>()
  const notices = useNotices()
  const route = activeRoute()
  const compact = state(false)
  const items = state<DataImage[]>([]),
    batches = state<ImportBatch[]>([]),
    total = state(0),
    page = state(1),
    pageSize = state(48)
  const annotationState = state('')
  const appliedSearch = state('')
  const search = state(''),
    batch = state(typeof route.query.batch === 'string' ? route.query.batch : ''),
    loading = state(true),
    error = state(''),
    busy = state(false)
  const preview = state<DataImage | null>(null),
    removing = state<DataImage[] | null>(null),
    actionError = state('')
  const selected = state<string[]>([])
  const clearing = state<{ request_id: string; images: DataImage[] } | null>(null)
  const clearResult = state<ClearResult>()
  const result = state<DeleteResult>()
  const locked = derive(
    () => busy.value || !!removing.value || !!clearing.value || aiImages.value !== undefined,
  )
  const grid = state<HTMLElement>()
  const {
    rectangle,
    start: startMarquee,
    click: marqueeClick,
    cancel: cancelMarquee,
  } = useImageMarquee(
    grid,
    selected,
    () =>
      !loading.value &&
      !locked.value &&
      !preview.value &&
      !(props.project.archived || !managesProject(props.project)),
  )
  const rectangleStyle = derive(() =>
    rectangle.value
      ? {
          left: `${rectangle.value.left}px`,
          top: `${rectangle.value.top}px`,
          width: `${rectangle.value.width}px`,
          height: `${rectangle.value.height}px`,
        }
      : undefined,
  )
  const previewIndex = derive(() => items.value.findIndex((item) => item.id === preview.value?.id))
  async function stepPreview(offset: number) {
    const origin = preview.value
    if (!origin || loading.value || previewIndex.value < 0) return
    const next = previewIndex.value + offset
    const item = items.value[next]
    if (item) {
      preview.value = item
      return
    }
    const target = page.value + offset
    if (target < 1 || target > Math.ceil(total.value / pageSize.value)) return
    const loaded = await load(target, appliedSearch.value)
    if (preview.value !== origin) return
    if (loaded) preview.value = (offset > 0 ? loaded[0] : loaded.at(-1)) ?? null
    else if (error.value) notices.error(error.value)
  }
  function openPreview(item: DataImage, event: MouseEvent | React.MouseEvent) {
    if (
      (event.ctrlKey || event.metaKey || event.shiftKey) &&
      !(props.project.archived || !managesProject(props.project))
    ) {
      select(item.id, event.shiftKey || !selected.value.includes(item.id))
    } else preview.value = item
  }
  const allSelected = derive(
    () => !!items.value.length && selected.value.length === items.value.length,
  )
  function select(id: string, checked: boolean) {
    if (loading.value || locked.value || props.project.archived || !managesProject(props.project))
      return
    selected.value = checked
      ? [...new Set([...selected.value, id])]
      : selected.value.filter((value) => value !== id)
  }
  let controller: AbortController | undefined
  const batchOptions = derive(() => [
    { label: '全部导入批次', value: '' },
    ...batches.value.map((item) => ({ label: item.name, value: item.id })),
  ])
  function confirmRemove(images: DataImage[]) {
    if (
      locked.value ||
      loading.value ||
      props.project.archived ||
      !managesProject(props.project) ||
      !images.length
    )
      return
    removing.value = [...images]
    preview.value = null
    result.value = undefined
    actionError.value = ''
  }
  function confirmClear() {
    if (locked.value || loading.value || props.project.archived || !managesProject(props.project))
      return
    const images = items.value.filter((item) => selected.value.includes(item.id))
    if (!images.length) return
    if (
      images.some(
        (item) => !Number.isInteger(item.annotation_revision) || item.annotation_revision! < 0,
      )
    ) {
      notices.error('图片标注版本信息缺失，请刷新页面后重试。')
      return
    }
    clearing.value = {
      request_id: crypto.randomUUID(),
      images: images.map((item) => ({ ...item })),
    }
    clearResult.value = undefined
    actionError.value = ''
    preview.value = null
  }
  async function clearAnnotations() {
    if (
      !clearing.value ||
      busy.value ||
      clearResult.value ||
      props.project.archived ||
      !managesProject(props.project)
    )
      return
    busy.value = true
    actionError.value = ''
    try {
      const selection = clearing.value
      const outcome = await request<ClearResult>(
        `${projectPath(props.project.id)}/images/bulk-clear-annotations`,
        {
          method: 'POST',
          body: JSON.stringify({
            request_id: selection.request_id,
            images: selection.images.map((item) => ({
              image_id: item.id,
              revision: item.annotation_revision,
            })),
          }),
        },
      )
      clearResult.value = outcome
      if (!outcome.skipped.length) {
        notices.success(`已清空 ${outcome.cleared_ids.length} 张图片的标注，并恢复为未标注`)
        clearing.value = null
      }
      preview.value = null
      await load(page.value)
      props.onChanged?.()
    } catch (cause) {
      actionError.value = message(cause)
    } finally {
      busy.value = false
    }
  }
  async function load(target = 1, filename = search.value): Promise<DataImage[] | undefined> {
    controller?.abort()
    const current = new AbortController()
    controller = current
    loading.value = true
    selected.value = []
    error.value = ''
    try {
      const query = new URLSearchParams({
        search: filename,
        annotation_state: annotationState.value,
        batch_id: batch.value,
        page: String(target),
        page_size: String(pageSize.value),
      })
      const result = await request<Page<DataImage>>(
        `${projectPath(props.project.id)}/images?${query}`,
        { signal: current.signal },
      )
      if (current.signal.aborted) return
      page.value = target
      appliedSearch.value = filename
      items.value = result.items
      total.value = result.total
      if (!result.items.length && target > 1) {
        return await load(target - 1, filename)
      }
      return result.items
    } catch (cause) {
      if (!current.signal.aborted) error.value = message(cause)
    } finally {
      if (!current.signal.aborted) loading.value = false
    }
  }
  function aiSaved() {
    void load(page.value)
    props.onChanged?.()
  }
  async function remove() {
    if (
      !removing.value ||
      busy.value ||
      result.value ||
      props.project.archived ||
      !managesProject(props.project)
    )
      return
    busy.value = true
    actionError.value = ''
    try {
      const images = removing.value
      let outcome: DeleteResult
      if (images.length === 1) {
        await request(`${projectPath(props.project.id)}/images/${images[0]!.id}`, {
          method: 'DELETE',
        })
        outcome = { deleted_ids: [images[0]!.id], already_deleted_ids: [], skipped: [] }
      } else {
        outcome = await request<DeleteResult>(
          `${projectPath(props.project.id)}/images/bulk-delete`,
          {
            method: 'POST',
            body: JSON.stringify({ image_ids: images.map((item) => item.id) }),
          },
        )
      }
      result.value = outcome
      if (!outcome.skipped.length) {
        notices.success(
          `已移除 ${outcome.deleted_ids.length + outcome.already_deleted_ids.length} 张图片`,
        )
        removing.value = null
      }
      preview.value = null
      await load(page.value)
      props.onChanged?.()
    } catch (cause) {
      actionError.value = message(cause)
    } finally {
      busy.value = false
    }
  }
  afterMount(async () => {
    void load()
    try {
      const available = await request<ImportBatch[]>(`${projectPath(props.project.id)}/imports`)
      if (Array.isArray(available)) batches.value = available
    } catch {
      /* Image browsing remains available when batch filters cannot load. */
    }
  })
  onDispose(() => controller?.abort())
  beforeLeave(() => !busy.value)
  beforeUpdate(() => !busy.value)
  const bindings = {
    batch,
    batchOptions,
    locked,
    annotationState,
    search,
    compact,
    items,
    error,
    allSelected,
    selected,
    loading,
    platformAdmin,
    aiImages,
    page,
    grid,
    rectangle,
    rectangleStyle,
    total,
    pageSize,
    preview,
    previewIndex,
    removing,
    busy,
    result,
    actionError,
    clearing,
    clearResult,
  }
  return () => {
    const batch = bindings.batch.value
    const batchOptions = bindings.batchOptions.value
    const locked = bindings.locked.value
    const annotationState = bindings.annotationState.value

    const search = bindings.search.value
    const compact = bindings.compact.value

    const items = bindings.items.value
    const error = bindings.error.value
    const allSelected = bindings.allSelected.value
    const selected = bindings.selected.value
    const loading = bindings.loading.value
    const platformAdmin = bindings.platformAdmin.value
    const aiImages = bindings.aiImages.value

    const page = bindings.page.value

    const rectangle = bindings.rectangle.value

    const rectangleStyle = bindings.rectangleStyle.value
    const total = bindings.total.value
    const pageSize = bindings.pageSize.value
    const preview = bindings.preview.value
    const previewIndex = bindings.previewIndex.value
    const removing = bindings.removing.value
    const busy = bindings.busy.value
    const result = bindings.result.value
    const actionError = bindings.actionError.value
    const clearing = bindings.clearing.value
    const clearResult = bindings.clearResult.value
    const { project } = props
    return (
      <>
        <Flex vertical gap="middle">
          <Card size="small">
            <Flex wrap gap="small" align="center">
              <Select
                aria-label="筛选导入批次"
                value={batch}
                options={batchOptions}
                disabled={locked}
                showSearch={{ optionFilterProp: 'label' }}
                virtual={false}
                style={{ width: 200, maxWidth: '100%' }}
                onChange={(value) => {
                  bindings.batch.value = value
                  void load()
                }}
              />
              <Select
                aria-label="筛选标注状态"
                value={annotationState}
                options={[
                  { label: '全部标注状态', value: '' },
                  ...Object.entries(stateLabels).map(([value, label]) => ({ value, label })),
                ]}
                disabled={locked}
                virtual={false}
                style={{ width: 150, maxWidth: '100%' }}
                onChange={(value) => {
                  bindings.annotationState.value = value
                  void load()
                }}
              />
              <Flex
                wrap
                gap="small"
                align="center"
                role="search"
                style={{ flex: '1 1 240px', maxWidth: 420, minWidth: 0 }}
              >
                <Input.Search
                  value={search}
                  onChange={(event) => {
                    bindings.search.value = event.currentTarget.value
                  }}
                  disabled={locked}
                  style={{ flex: '1 1 100px', minWidth: 0 }}
                  aria-label="搜索图片"
                  placeholder="按文件名搜索"
                  enterButton="搜索"
                  onSearch={() => {
                    if (!locked) void load()
                  }}
                />
              </Flex>
              <Space.Compact
                style={{ marginInlineStart: 'auto' }}
                role="group"
                aria-label="图片排列密度"
              >
                <Button
                  aria-label="标准网格"
                  aria-pressed={!compact}
                  type={!compact ? 'primary' : 'default'}
                  onClick={() => {
                    bindings.compact.value = false
                  }}
                >
                  <LayoutGrid size={15} />
                </Button>
                <Button
                  aria-label="紧凑网格"
                  aria-pressed={compact}
                  type={compact ? 'primary' : 'default'}
                  onClick={() => {
                    bindings.compact.value = true
                  }}
                >
                  <Grid3X3 size={15} />
                </Button>
              </Space.Compact>
            </Flex>
            {!(project.archived || !managesProject(project)) && items.length && !error ? (
              <>
                <Divider style={{ margin: '12px 0' }} />
                <Flex align="center" wrap gap="small">
                  <Checkbox
                    checked={allSelected}
                    indeterminate={!!selected.length && !allSelected}
                    disabled={loading || locked}
                    onChange={(event) => {
                      bindings.selected.value = event.target.checked
                        ? items.map((item) => item.id)
                        : []
                    }}
                  >
                    全选当前页
                  </Checkbox>
                  <Typography.Text type="secondary">
                    已选 {selected.length} 张{selected.length ? ' · 翻页后清空' : ''}
                  </Typography.Text>
                  {selected.length ? (
                    <>
                      {platformAdmin ? (
                        <Button
                          size="small"
                          disabled={
                            !selected.length ||
                            locked ||
                            loading ||
                            project.archived ||
                            !managesProject(project)
                          }
                          onClick={() => {
                            bindings.aiImages.value = [...selected]
                          }}
                        >
                          AI 辅助标注
                        </Button>
                      ) : null}
                      {platformAdmin ? (
                        <Button
                          size="small"
                          disabled={!selected.length || selected.length > 50 || locked || loading}
                          onClick={() => {
                            openAssistant(project.id, selected)
                          }}
                        >
                          交给 AI 助手
                        </Button>
                      ) : null}
                      <Button
                        size="small"
                        disabled={!selected.length || locked || loading}
                        onClick={() => {
                          bindings.selected.value = []
                        }}
                      >
                        取消选择
                      </Button>
                      <Button
                        size="small"
                        danger
                        icon={<Trash2 size={14} />}
                        disabled={!selected.length || locked || loading}
                        onClick={() => {
                          confirmRemove(items.filter((item) => selected.includes(item.id)))
                        }}
                      >
                        批量删除
                      </Button>
                      <Button
                        size="small"
                        icon={<Eraser size={14} />}
                        disabled={!selected.length || locked || loading}
                        onClick={confirmClear}
                      >
                        批量清空标注
                      </Button>
                    </>
                  ) : null}
                  <Popover
                    placement="bottomRight"
                    content="拖动鼠标框选 · Ctrl / ⌘ 切换选择 · Shift 追加 · Esc 撤销最近一次框选"
                  >
                    <Button size="small" type="text" icon={<MousePointer2 size={14} />}>
                      框选快捷键
                    </Button>
                  </Popover>
                </Flex>
              </>
            ) : null}
          </Card>
          {error ? (
            <Alert
              type="error"
              showIcon
              role="alert"
              message={error}
              action={
                <Button
                  size="small"
                  onClick={() => {
                    load(page)
                  }}
                >
                  重试
                </Button>
              }
            />
          ) : null}
          {loading ? (
            <Flex
              wrap
              gap="small"
              align="center"
              role="status"
              aria-label="正在加载图片"
              style={mediaGrid(compact ? 168 : 232)}
            >
              {Array.from({ length: 8 }, (_, index) => (
                <Card key={index} size="small" styles={{ body: { padding: 0 } }}>
                  <Skeleton.Image active style={{ width: '100%', height: 120, display: 'block' }} />
                  <div style={{ padding: '8px 12px 10px' }}>
                    <Skeleton active title={{ width: '70%' }} paragraph={{ rows: 1 }} />
                  </div>
                </Card>
              ))}
            </Flex>
          ) : !error && !items.length ? (
            <Card size="small">
              <Flex vertical align="center" gap="small" style={{ paddingBlock: 24 }}>
                <Images size={36} color="var(--ant-color-text-quaternary)" />
                <Typography.Title level={4} style={{ marginBlock: 0 }}>
                  {search || batch || annotationState ? '没有匹配的图片' : '项目中还没有图片'}
                </Typography.Title>
                <Typography.Text type="secondary">
                  {search || batch || annotationState
                    ? '请调整文件名、导入批次或标注状态。'
                    : '可导入图片，或从视频中抽帧生成图片。'}
                </Typography.Text>
                {!(project.archived || !managesProject(project)) &&
                !search &&
                !batch &&
                !annotationState ? (
                  <RouteLink to={`/projects/${project.id}/imports`}>
                    {({ href, navigate }) => (
                      <Button type="primary" href={href} onClick={navigate}>
                        导入第一批数据
                      </Button>
                    )}
                  </RouteLink>
                ) : null}
              </Flex>
            </Card>
          ) : !error ? (
            <Flex
              wrap
              gap="small"
              align="center"
              ref={bindings.grid.bind}
              onPointerDown={startMarquee}
              onClickCapture={marqueeClick}
              onDragStart={(event) => {
                event.preventDefault()
              }}
              onContextMenu={cancelMarquee}
              style={{
                ...mediaGrid(compact ? 168 : 232),
                position: 'relative',
                userSelect: 'none',
              }}
            >
              {(items ?? []).map((item) => (
                <Card
                  size="small"
                  hoverable
                  key={item.id}
                  styles={{ body: { padding: 0 } }}
                  data-image-id={item.id}
                  style={{
                    position: 'relative',
                    minWidth: 0,
                    overflow: 'hidden',
                    maxWidth: '100%',
                    outline: selected.includes(item.id)
                      ? '2px solid var(--ant-color-primary)'
                      : undefined,
                    outlineOffset: selected.includes(item.id) ? -2 : undefined,
                  }}
                >
                  {!(project.archived || !managesProject(project)) ? (
                    <div
                      style={{
                        position: 'absolute' as const,
                        top: 8,
                        left: 8,
                        zIndex: 1,
                        background: 'var(--ant-color-bg-container)',
                        borderRadius: 4,
                        padding: '0 4px',
                        boxShadow: 'var(--ant-box-shadow-tertiary)',
                      }}
                      data-image-selection=""
                    >
                      <Checkbox
                        checked={selected.includes(item.id)}
                        disabled={locked}
                        aria-label={`选择图片 ${item.filename}`}
                        onChange={(event) => {
                          select(item.id, event.target.checked)
                        }}
                      />
                    </div>
                  ) : null}
                  <Button
                    type="text"
                    aria-label={`查看图片 ${item.filename}`}
                    onClick={(event) => {
                      openPreview(item, event)
                    }}
                    style={{
                      border: 0,
                      padding: 0,
                      width: '100%',
                      cursor: 'pointer',
                      height: 'auto',
                      display: 'block',
                      background: 'transparent',
                    }}
                    data-image-preview=""
                  >
                    <Thumbnail
                      name={item.filename}
                      src={imageUrl(project.id, item.id, 'thumbnail')}
                    />
                  </Button>
                  <Flex vertical gap={4} style={{ padding: '8px 12px 10px', minWidth: 0 }}>
                    <MediaName name={item.filename} />
                    <Flex wrap gap={8} align="center">
                      <Typography.Text type="secondary">
                        {item.width}
                        {' × '}
                        {item.height}
                      </Typography.Text>
                      <Tag
                        variant="filled"
                        color={
                          item.annotation_state === 'completed'
                            ? 'success'
                            : item.annotation_state === 'empty'
                              ? 'processing'
                              : 'default'
                        }
                      >
                        {stateLabels[item.annotation_state || 'unannotated']}
                      </Tag>
                      {!(project.archived || !managesProject(project)) ? (
                        <Button
                          type="text"
                          size="small"
                          aria-label={`删除图片 ${item.filename}`}
                          disabled={locked}
                          title="删除图片"
                          icon={<Trash2 size={14} />}
                          onClick={() => {
                            confirmRemove([item])
                          }}
                          style={{ marginInlineStart: 'auto' }}
                        />
                      ) : null}
                    </Flex>
                  </Flex>
                </Card>
              ))}
              {rectangle ? (
                <div
                  aria-hidden="true"
                  style={Object.assign(
                    {
                      position: 'absolute' as const,
                      pointerEvents: 'none' as const,
                      border: '1px solid var(--ant-color-primary)',
                      background: 'var(--ant-color-primary-bg)',
                      opacity: 0.65,
                    },
                    rectangleStyle,
                  )}
                />
              ) : null}
            </Flex>
          ) : null}
          {total && !error ? (
            <PagePagination
              page={page}
              pageSize={pageSize}
              total={total}
              busy={loading || locked}
              onChange={load}
              onSizeChange={(event) => {
                bindings.pageSize.value = event
                load(1)
              }}
            />
          ) : null}
        </Flex>
        {preview ? (
          <ImagePreviewDialog
            project={project}
            image={preview}
            position={(page - 1) * pageSize + previewIndex + 1}
            total={total}
            busy={loading}
            onStep={stepPreview}
            onClose={() => {
              bindings.preview.value = null
            }}
            onRemove={() => {
              confirmRemove([preview])
            }}
          />
        ) : null}
        {removing ? (
          <AppDialog
            title={removing.length > 1 ? '批量删除图片' : '删除图片'}
            busy={busy}
            onClose={() => {
              bindings.removing.value = null
            }}
          >
            <Flex vertical gap="middle">
              {!result ? (
                <>
                  <p>
                    {removing.length === 1
                      ? `确定从当前项目移除「${removing[0]!.filename}」？`
                      : `确定从当前项目移除所选的 ${removing.length} 张图片？`}
                  </p>
                  <p>
                    {
                      ' 图片及标注将一起移入回收站，可恢复。旧数据集和验证报告保持不变；正在执行的任务占用图片时会跳过。 '
                    }
                  </p>
                  <p>
                    {
                      ' 移入回收站不会释放空间。可在图片回收站永久删除无历史引用的图片；电脑上的源文件不受影响。 '
                    }
                  </p>
                  {removing.length > 1 ? (
                    <ul>
                      {(removing ?? []).map((item) => (
                        <li key={item.id}>{item.filename}</li>
                      ))}
                    </ul>
                  ) : null}
                </>
              ) : (
                <>
                  <Alert
                    type="warning"
                    showIcon
                    message={`已删除 ${result.deleted_ids.length} 张，已被移除 ${result.already_deleted_ids.length} 张，未删除 ${result.skipped.length} 张。`}
                  />
                  <ul>
                    {(result.skipped ?? []).map((item) => (
                      <li key={item.id}>
                        <strong>{item.filename || '图片不存在或不属于当前项目'}</strong>
                        <p>{item.reason}</p>
                      </li>
                    ))}
                  </ul>
                </>
              )}
              {actionError ? (
                <Alert type="error" showIcon role="alert" message={actionError} />
              ) : null}
            </Flex>
            <Flex justify="end" wrap gap="small" style={{ marginBlockStart: 16 }}>
              <Button
                disabled={busy}
                onClick={() => {
                  bindings.removing.value = null
                }}
              >
                {result ? '关闭' : '保留图片'}
              </Button>
              {!result ? (
                <Button
                  danger
                  type="primary"
                  aria-label={busy ? '正在删除…' : '确认删除'}
                  loading={busy}
                  disabled={busy}
                  onClick={remove}
                >
                  {busy ? '正在删除…' : '确认删除'}
                </Button>
              ) : null}
            </Flex>
          </AppDialog>
        ) : null}
        {aiImages !== undefined ? (
          <AIJobsDialog
            projectId={project.id}
            imageIds={aiImages}
            readonly={project.archived || !managesProject(project)}
            onClose={() => {
              bindings.aiImages.value = undefined
            }}
            onSaved={aiSaved}
          />
        ) : null}
        {clearing ? (
          <AppDialog
            title="批量清空标注"
            busy={busy}
            onClose={() => {
              bindings.clearing.value = null
            }}
          >
            <Flex vertical gap="middle">
              {!clearResult ? (
                <>
                  <p>
                    {'确定清空所选 '}
                    {clearing.images.length}
                    {' 张图片的标注？'}
                  </p>
                  <p>
                    {'将删除这些图片的全部目标框，取消无目标确认，并恢复为未标注。此操作不能撤销。'}
                  </p>
                  <p>
                    {
                      ' 图片、项目类别、已有数据集版本和模型保留。标注被其他页面更新的图片会跳过，请刷新后重新检查。 '
                    }
                  </p>
                  <ul>
                    {(clearing.images ?? []).map((item) => (
                      <li key={item.id}>{item.filename}</li>
                    ))}
                  </ul>
                </>
              ) : (
                <>
                  <Alert
                    type="warning"
                    showIcon
                    message={`已清空 ${clearResult.cleared_ids.length} 张，未清空 ${clearResult.skipped.length} 张。`}
                  />
                  <ul>
                    {(clearResult.skipped ?? []).map((item) => (
                      <li key={item.id}>
                        <strong>
                          {clearing.images.find((image) => image.id === item.id)?.filename ||
                            '图片不可用'}
                        </strong>
                        <p>{item.reason}</p>
                      </li>
                    ))}
                  </ul>
                </>
              )}
              {actionError ? (
                <Alert type="error" showIcon role="alert" message={actionError} />
              ) : null}
            </Flex>
            <Flex justify="end" wrap gap="small" style={{ marginBlockStart: 16 }}>
              <Button
                disabled={busy}
                onClick={() => {
                  bindings.clearing.value = null
                }}
              >
                {clearResult ? '关闭' : '保留标注'}
              </Button>
              {!clearResult ? (
                <Button
                  danger
                  type="primary"
                  loading={busy}
                  disabled={busy}
                  onClick={clearAnnotations}
                >
                  确认清空标注
                </Button>
              ) : null}
            </Flex>
          </AppDialog>
        ) : null}
      </>
    )
  }
})
