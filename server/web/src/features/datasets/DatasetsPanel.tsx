import { RecordChoice } from '../../components/RecordChoice'
import { MediaName, Thumbnail, mediaGrid } from '../../components/MediaTile'
import {
  Alert,
  Badge,
  Button,
  Card,
  Flex,
  Segmented,
  Skeleton,
  Space,
  Tabs,
  Typography,
} from 'antd'

import RecordMenu from '../../components/RecordMenu'
import { Plus, RefreshCw } from 'lucide-react'
import AppDialog from '../../components/AppDialog'
import PagePagination from '../../components/PagePagination'
import { useNotices } from '../../components/Notices'
import { message, request } from '../../lib/http'
import { activeRoute, navigationService, RouteLink } from '../../lib/navigation'
import { afterMount, derive, observe, onDispose, state, view } from '../../lib/viewModel'
import { managesProject, runsModels } from '../accounts/session'
import AnnotationCanvas from '../annotations/AnnotationCanvas'
import ImageReferences from '../projects/ImageReferences'
import { dateLabel, imageUrl, type Page, type Project, projectPath } from '../projects/api'
import type { ValidationRun } from '../validation/api'
import DatasetCreateDialog from './DatasetCreateDialog'
import DatasetDeleteDialog from './DatasetDeleteDialog'
import DatasetLineage from './DatasetLineage'
import DatasetReportView, { CategoryDistribution } from './DatasetReport'
import { type DatasetImage, type DatasetVersion, splitLabels } from './api'

type Props = { project: Project } & { onChanged?: (...args: []) => void }
export default view<Props>((props) => {
  const route = activeRoute()
  const router = navigationService()
  const notices = useNotices()
  const versions = state<DatasetVersion[]>([]),
    total = state(0),
    page = state(1),
    pageSize = state(20),
    loading = state(false),
    error = state('')
  const selected = state<DatasetVersion | null>(null),
    createBase = state<DatasetVersion | null>(null),
    creating = state(false),
    sourceRun = state<ValidationRun | null>(null),
    removing = state<DatasetVersion | null>(null)
  const deletionResult = state<{ name: string; reclaimable_images: number; recycle_href: string }>()
  const images = state<DatasetImage[]>([]),
    imageTotal = state(0),
    imagePage = state(1),
    imagePageSize = state(12),
    split = state(''),
    imageLoading = state(false),
    imageError = state(''),
    preview = state<DatasetImage | null>(null)
  const exporting = state(false),
    exportError = state('')
  const base = () => `${projectPath(props.project.id)}/datasets`
  let imageController: AbortController | undefined,
    exportController: AbortController | undefined,
    disposed = false
  const frozenBoxes = derive(
    () =>
      preview.value?.objects.map((box) => ({
        ...box,
        id: box.id.replaceAll('-', ''),
        category_id: box.category_id.replaceAll('-', ''),
      })) ?? [],
  )
  async function load(target = 1) {
    loading.value = true
    error.value = ''
    try {
      const result = await request<Page<DatasetVersion>>(
        `${base()}?page=${target}&page_size=${pageSize.value}`,
      )
      if (disposed) return
      versions.value = result.items
      total.value = result.total
      page.value = target
      if (
        !selected.value &&
        result.items[0] &&
        !route.query.review &&
        typeof route.query.version !== 'string'
      )
        await select(result.items[0])
    } catch (cause) {
      if (!disposed) error.value = message(cause)
    } finally {
      loading.value = false
    }
  }
  function create(version: DatasetVersion | null = null, run: ValidationRun | null = null) {
    sourceRun.value = run
    createBase.value = version
    creating.value = true
  }
  function closeCreate() {
    creating.value = false
    if (route.query.review) void router.replace({ query: { version: createBase.value?.id } })
  }
  async function created(version: DatasetVersion) {
    creating.value = false
    notices.success('数据集版本已固定')
    await select(version)
    await router.replace({ query: { version: version.id } })
    await load()
    props.onChanged?.()
  }
  async function select(version: DatasetVersion) {
    selected.value = version
    split.value = ''
    preview.value = null
    exportError.value = ''
    await loadImages()
  }
  function chooseVersion(version: DatasetVersion) {
    if (route.query.version === version.id) void select(version)
    else void router.push({ query: { version: version.id } })
  }
  async function loadImages(target = 1) {
    if (!selected.value) return
    imageController?.abort()
    const controller = new AbortController()
    imageController = controller
    imageLoading.value = true
    imageError.value = ''
    imageTotal.value = 0
    images.value = []
    try {
      const result = await request<Page<DatasetImage>>(
        `${base()}/${selected.value.id}/images?split=${split.value}&page=${target}&page_size=${imagePageSize.value}`,
        { signal: controller.signal },
      )
      if (controller.signal.aborted || disposed) return
      images.value = result.items
      imageTotal.value = result.total
      imagePage.value = target
    } catch (cause) {
      if (!controller.signal.aborted) imageError.value = message(cause)
    } finally {
      if (!controller.signal.aborted) imageLoading.value = false
    }
  }
  function confirmRemove() {
    removing.value = selected.value
  }
  async function removed(result: {
    name: string
    reclaimable_images: number
    recycle_href: string
  }) {
    deletionResult.value = result
    versions.value = versions.value.filter((version) => version.id !== removing.value?.id)
    selected.value = null
    removing.value = null
    notices.success('版本已删除，工作区图片和标注保留')
    if (route.query.version) await router.replace({ query: { ...route.query, version: undefined } })
    await load()
    props.onChanged?.()
  }
  async function exportVersion() {
    if (!selected.value || exporting.value) return
    const id = selected.value.id
    exporting.value = true
    exportError.value = ''
    exportController = new AbortController()
    try {
      const response = await fetch(`/api${base()}/${id}/export`, {
        signal: AbortSignal.any([exportController.signal, AbortSignal.timeout(600000)]),
      })
      if (!response.ok) {
        const data: unknown = await response.json().catch(() => null)
        throw new Error(
          data && typeof data === 'object' && 'message' in data && typeof data.message === 'string'
            ? data.message
            : '导出失败，请稍后重试',
        )
      }
      const blob = await response.blob()
      if (disposed) return
      const url = URL.createObjectURL(blob),
        link = document.createElement('a')
      link.href = url
      link.download = `dataset-${id}.zip`
      link.click()
      setTimeout(() => URL.revokeObjectURL(url), 10000)
      notices.success('数据包已生成，包含固定类别、图片和标注')
    } catch (cause) {
      if (!disposed) exportError.value = message(cause)
    } finally {
      exporting.value = false
    }
  }
  afterMount(async () => {
    await load()
    await selectLinkedVersion()
  })
  let linkGeneration = 0
  async function selectLinkedVersion() {
    const generation = ++linkGeneration
    if (typeof route.query.version === 'string' || typeof route.query.review === 'string') {
      selected.value = null
      imageController?.abort()
      images.value = []
      error.value = ''
      try {
        const run =
          typeof route.query.review === 'string'
            ? await request<ValidationRun>(
                `${projectPath(props.project.id)}/validations/${encodeURIComponent(route.query.review)}`,
              )
            : null
        if (disposed || generation !== linkGeneration) return
        const version = await request<DatasetVersion>(
          `${base()}/${encodeURIComponent(run?.dataset_id ?? String(route.query.version))}`,
        )
        if (disposed || generation !== linkGeneration) return
        if (run && !(props.project.archived || !runsModels(props.project))) create(version, run)
        await select(version)
      } catch (cause) {
        if (!disposed && generation === linkGeneration) error.value = message(cause)
      }
    } else if (!selected.value && versions.value[0]) {
      await select(versions.value[0])
    }
  }
  observe([() => route.query.version, () => route.query.review], () => {
    creating.value = false
    preview.value = null
    removing.value = null
    void selectLinkedVersion()
  })
  onDispose(() => {
    disposed = true
    imageController?.abort()
    exportController?.abort()
  })
  const bindings = {
    deletionResult,
    loading,
    page,
    error,
    versions,
    selected,
    total,
    pageSize,
    exporting,
    exportError,
    imageTotal,
    split,
    imageError,
    imageLoading,
    images,
    preview,
    imagePage,
    imagePageSize,
    creating,
    createBase,
    sourceRun,
    removing,
    frozenBoxes,
  }
  return () => {
    const deletionResult = bindings.deletionResult.value
    const loading = bindings.loading.value
    const page = bindings.page.value

    const error = bindings.error.value
    const versions = bindings.versions.value
    const selected = bindings.selected.value
    const total = bindings.total.value

    const pageSize = bindings.pageSize.value

    const exporting = bindings.exporting.value
    const exportError = bindings.exportError.value
    const imageTotal = bindings.imageTotal.value
    const split = bindings.split.value

    const imageError = bindings.imageError.value
    const imageLoading = bindings.imageLoading.value
    const images = bindings.images.value
    const preview = bindings.preview.value

    const imagePage = bindings.imagePage.value
    const imagePageSize = bindings.imagePageSize.value
    const creating = bindings.creating.value
    const createBase = bindings.createBase.value
    const sourceRun = bindings.sourceRun.value
    const removing = bindings.removing.value
    const frozenBoxes = bindings.frozenBoxes.value
    const { project } = props
    return (
      <>
        {deletionResult ? (
          <Alert
            type="info"
            showIcon
            message={
              <>
                已删除「{deletionResult.name}」快照，本次未删除原图。预览时有{' '}
                {deletionResult.reclaimable_images} 张图片可进一步回收。
                <RouteLink to={deletionResult.recycle_href}>查看可清理的回收站图片</RouteLink>
                ，永久删除前会重新检查。
              </>
            }
          />
        ) : null}
        {error ? <Alert type="error" showIcon role="alert" message={error} /> : null}
        <Flex align="start" wrap gap={16}>
          <Card
            size="small"
            aria-label="选择数据集版本"
            style={{ flex: '0 1 320px', minWidth: 0, maxWidth: '100%' }}
          >
            <Flex align="center" justify="space-between" gap={8} wrap>
              <Typography.Title level={5} style={{ marginBlock: 0 }}>
                版本列表
                <Typography.Text type="secondary" style={{ marginInlineStart: 8 }}>
                  {total}
                </Typography.Text>
              </Typography.Title>
              <Flex wrap gap="small" align="center">
                <Button
                  aria-label="刷新"
                  title="刷新"
                  type="text"
                  size="small"
                  loading={loading}
                  icon={<RefreshCw size={14} />}
                  onClick={() => {
                    load(page)
                  }}
                ></Button>
                {!(project.archived || !runsModels(project)) ? (
                  <Button
                    type="primary"
                    size="small"
                    icon={<Plus size={15} />}
                    onClick={() => {
                      create()
                    }}
                  >
                    创建版本
                  </Button>
                ) : null}
              </Flex>
            </Flex>
            <Flex
              vertical
              gap={4}
              role="list"
              style={{ marginBlockStart: 12, maxHeight: '65vh', overflowY: 'auto' }}
            >
              {versions.map((version) => (
                <div role="listitem" key={version.id}>
                  <RecordChoice
                    name={version.name}
                    selected={selected?.id === version.id}
                    label={'查看版本 ' + version.name}
                    meta={
                      version.report.total.toLocaleString() +
                      ' 张图片 · ' +
                      dateLabel(version.created_at)
                    }
                    onClick={() => chooseVersion(version)}
                  />
                </div>
              ))}
            </Flex>
            {(total > pageSize || pageSize !== 20) && total > 0 ? (
              <PagePagination
                page={page}
                pageSize={pageSize}
                total={total}
                busy={loading}
                onChange={load}
                onSizeChange={(event) => {
                  bindings.pageSize.value = event
                  load(1)
                }}
              />
            ) : null}
          </Card>
          {!loading && !versions.length && !error ? (
            <Card size="small" style={{ flex: 1 }}>
              <Flex vertical align="center" gap="small" style={{ paddingBlock: 24 }}>
                <Typography.Title level={4} style={{ marginBlock: 0 }}>
                  还没有数据集版本
                </Typography.Title>
                <Typography.Text type="secondary" style={{ textAlign: 'center' }}>
                  先完成标注，再检查数据并创建第一个版本。
                </Typography.Text>
                {!(project.archived || !runsModels(project)) ? (
                  <Button
                    type="primary"
                    icon={<Plus size={15} />}
                    onClick={() => {
                      create()
                    }}
                  >
                    创建第一个版本
                  </Button>
                ) : null}
              </Flex>
            </Card>
          ) : null}
          {selected ? (
            <Card
              size="small"
              style={{ flex: '1 1 min(100%, 560px)', minWidth: 0 }}
              styles={{ body: { padding: 20, display: 'flex', flexDirection: 'column', gap: 16 } }}
            >
              <Flex align="center" justify="space-between" wrap gap="middle">
                <div style={{ minWidth: 0, flex: '1 1 240px', overflowWrap: 'anywhere' }}>
                  <Typography.Title level={4} style={{ marginBlock: 0 }}>
                    {selected.name}
                  </Typography.Title>
                  {selected.description && (
                    <Typography.Text type="secondary">{selected.description}</Typography.Text>
                  )}
                </div>
                <Flex wrap gap="small" align="center">
                  {!(project.archived || !runsModels(project)) ? (
                    <RouteLink to={`/projects/${project.id}/training?dataset=${selected.id}`}>
                      {({ href, navigate }) => (
                        <Button type="primary" href={href} onClick={navigate}>
                          用于训练
                        </Button>
                      )}
                    </RouteLink>
                  ) : null}
                  {!(project.archived || !runsModels(project)) ? (
                    <Button
                      onClick={() => {
                        create(selected)
                      }}
                    >
                      创建迭代版本
                    </Button>
                  ) : null}
                  {managesProject(project) && (
                    <RecordMenu
                      label="更多版本操作"
                      disabled={exporting}
                      items={[
                        { label: '导出 YOLO', select: exportVersion },
                        { label: '查看删除影响', select: confirmRemove },
                      ]}
                    />
                  )}
                </Flex>
              </Flex>
              {exportError ? (
                <Alert type="error" showIcon role="alert" message={exportError} />
              ) : null}
              {exporting ? (
                <Typography.Text type="secondary" role="status">
                  正在核验原图并打包，请保持页面打开…
                </Typography.Text>
              ) : null}
              <DatasetLineage
                version={selected}
                baseName={versions.find((v) => v.id === selected.base_version_id)?.name}
              />
              <Tabs
                key={selected.id}
                defaultActiveKey="images"
                items={[
                  {
                    key: 'images',
                    label: '版本图片',
                    children: (
                      <Flex component="section" vertical gap="middle" aria-label="版本图片">
                        <Flex align="center" justify="space-between" wrap gap={12}>
                          <Segmented
                            aria-label="版本集合筛选"
                            value={split}
                            options={[
                              {
                                label: '全部 ' + selected.report.total.toLocaleString(),
                                value: '',
                              },
                              ...Object.entries(splitLabels).map(([value, label]) => ({
                                value,
                                label:
                                  label +
                                  ' ' +
                                  selected.report.splits[
                                    value as keyof typeof splitLabels
                                  ].toLocaleString(),
                              })),
                            ]}
                            onChange={(value) => {
                              bindings.split.value = value
                              void loadImages()
                            }}
                          />
                          <Typography.Text type="secondary">
                            {selected.report.objects.toLocaleString()} 个标注目标 ·{' '}
                            {selected.report.empty_images} 张无目标图片
                          </Typography.Text>
                        </Flex>
                        {imageError ? (
                          <Alert
                            type="error"
                            showIcon
                            role="alert"
                            message={imageError}
                            action={
                              <Button
                                size="small"
                                onClick={() => {
                                  loadImages()
                                }}
                              >
                                重试
                              </Button>
                            }
                          />
                        ) : null}
                        {imageLoading ? (
                          <div style={mediaGrid(180)}>
                            {Array.from({ length: 8 }, (_, index) => (
                              <Card key={index} size="small" styles={{ body: { padding: 12 } }}>
                                <Skeleton.Image active style={{ width: '100%', height: 96 }} />
                                <Skeleton active title={false} paragraph={{ rows: 2 }} />
                              </Card>
                            ))}
                          </div>
                        ) : (
                          <div style={mediaGrid(180)}>
                            {(images ?? []).map((item) => (
                              <Button
                                key={item.id}
                                aria-label={`查看版本图片 ${item.filename}`}
                                onClick={() => {
                                  bindings.preview.value = item
                                }}
                                style={{
                                  minWidth: 0,
                                  width: '100%',
                                  height: 'auto',
                                  padding: 0,
                                  overflow: 'hidden',
                                  display: 'block',
                                  textAlign: 'start',
                                }}
                              >
                                <Thumbnail
                                  src={imageUrl(project.id, item.id, 'thumbnail')}
                                  name={item.filename}
                                />
                                <Flex vertical gap={4} style={{ padding: 12, minWidth: 0 }}>
                                  <MediaName name={item.filename} />
                                  <Typography.Text type="secondary">
                                    {splitLabels[item.split]}
                                    {' · '}
                                    {item.objects.length}
                                    {' 个目标'}
                                  </Typography.Text>
                                </Flex>
                              </Button>
                            ))}
                          </div>
                        )}
                        {!imageLoading && !imageError && !images.length && (
                          <Typography.Text type="secondary">当前集合没有图片。</Typography.Text>
                        )}
                        {imageTotal ? (
                          <PagePagination
                            page={imagePage}
                            pageSize={imagePageSize}
                            total={imageTotal}
                            busy={imageLoading}
                            onChange={loadImages}
                            onSizeChange={(event) => {
                              bindings.imagePageSize.value = event
                              loadImages(1)
                            }}
                          />
                        ) : null}
                      </Flex>
                    ),
                  },
                  {
                    key: 'checks',
                    label: (
                      <Space size={6}>
                        数据检查
                        {(selected.report.errors.length > 0 ||
                          selected.report.warnings.length > 0) && (
                          <Badge
                            status={selected.report.errors.length ? 'error' : 'warning'}
                            text={selected.report.errors.length + selected.report.warnings.length}
                          />
                        )}
                      </Space>
                    ),
                    children: (
                      <DatasetReportView
                        saved
                        report={selected.report}
                        iteration={!!selected.base_version_id}
                      />
                    ),
                  },
                  {
                    key: 'classes',
                    label: '类别分布 · ' + selected.report.categories.length,
                    children: <CategoryDistribution categories={selected.report.categories} />,
                  },
                ]}
              />
            </Card>
          ) : null}
        </Flex>
        {creating ? (
          <DatasetCreateDialog
            projectId={project.id}
            base={createBase}
            run={sourceRun}
            onClose={closeCreate}
            onCreated={created}
          />
        ) : null}
        {removing ? (
          <DatasetDeleteDialog
            key={removing.id}
            projectId={project.id}
            versionId={removing.id}
            name={removing.name}
            onClose={() => {
              bindings.removing.value = null
            }}
            onDeleted={removed}
          />
        ) : null}
        {preview && selected ? (
          <AppDialog
            title={`${selected.name} · ${preview.filename}`}
            wide
            onClose={() => {
              bindings.preview.value = null
            }}
          >
            <div>
              <AnnotationCanvas
                src={imageUrl(project.id, preview.id, 'original')}
                width={preview.width}
                height={preview.height}
                boxes={frozenBoxes}
                categories={selected.report.categories}
                category=""
                selected=""
                readonly
              />
            </div>
            <p>
              {splitLabels[preview.split]}
              {' · 标注修订 '}
              {preview.revision}
              {' · '}
              {preview.state === 'empty' ? '已确认无目标' : `${preview.objects.length} 个目标`}
              {'，此处仅查看版本快照。 '}
            </p>
            <Flex vertical gap="middle">
              <ImageReferences
                showLocation
                projectId={project.id}
                imageId={preview.id}
                onNavigate={() => {
                  bindings.preview.value = null
                }}
              />
            </Flex>
          </AppDialog>
        ) : null}
      </>
    )
  }
})
