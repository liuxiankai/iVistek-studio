import {
  Alert,
  Button,
  Card,
  Col,
  Flex,
  Input,
  Row,
  Segmented,
  Skeleton,
  Space,
  Table,
  Tag,
  Typography,
  Upload,
} from 'antd'

import { FileImage, Film, RefreshCw, UploadCloud, X } from 'lucide-react'
import AppDialog from '../../components/AppDialog'
import PagePagination from '../../components/PagePagination'
import { useNotices } from '../../components/Notices'
import { message, request } from '../../lib/http'
import { RouteLink } from '../../lib/navigation'
import { uploadFile } from '../../lib/upload'
import { afterMount, derive, onDispose, state, view } from '../../lib/viewModel'
import { runsModels } from '../accounts/session'
import ImportProgress from './ImportProgressView'
import VideoImportPanel from './VideoImportPanel'
import { type ImportBatch, type ImportIssue, type Project, projectPath } from './api'
import { activeImport, batchProgress, byteLabel } from './importProgress'

type UploadItem = { file: File; id: string; name: string }
type Props = { project: Project } & { onChanged?: (...args: []) => void }
export default view<Props>((props) => {
  const notices = useNotices()
  const mode = state<'images' | 'video'>('images')
  // 宽屏才让上传面板吸顶；窄屏两栏堆叠后吸顶会遮住记录列表
  const wideViewport = window.matchMedia('(min-width: 992px)')
  const wide = state(wideViewport.matches)
  const syncWide = (event: MediaQueryListEvent) => {
    wide.value = event.matches
  }
  afterMount(() => wideViewport.addEventListener('change', syncWide))
  onDispose(() => wideViewport.removeEventListener('change', syncWide))
  const videoBusy = state(false),
    activeVideoId = state('')
  const batches = state<ImportBatch[]>([]),
    selected = state<File[]>([]),
    name = state(''),
    error = state(''),
    loadError = state(''),
    uploadErrors = state<string[]>([])
  const uploading = state(false),
    loaded = state(false),
    sent = state(0),
    handling = state('')
  const issueBatch = state<ImportBatch | null>(null),
    issues = state<ImportIssue[]>([]),
    issueTotal = state(0),
    issuePage = state(1),
    issuePageSize = state(50),
    issueLoading = state(false),
    issueError = state('')
  const activeUpload = state<ImportBatch | null>(null)
  const phase = state<'preparing' | 'uploading' | 'submitting'>('preparing')
  const currentFile = state<File | null>(null),
    filePercentage = state(0),
    transferred = state(0)
  const selectedSize = derive(() => selected.value.reduce((sum, file) => sum + file.size, 0))
  const activeCount = derive(() => batches.value.filter(activeImport).length)
  const recordPage = state(1)
  const recordSize = state(12)
  const issuesOnly = state(false)
  const hasIssues = (batch: ImportBatch) =>
    batch.failed > 0 || batch.duplicate > 0 || batch.state === 'failed'
  const issueCount = derive(() => batches.value.filter(hasIssues).length)
  const displayBatches = derive(() =>
    batches.value
      .filter((batch) => !issuesOnly.value || hasIssues(batch))
      .sort((a, b) => Number(activeImport(b)) - Number(activeImport(a))),
  )
  const labels = {
    uploading: '待完成上传',
    queued: '等待处理',
    running: '正在处理',
    completed: '处理完成',
    cancelled: '已取消',
    failed: '处理失败',
  }
  const fileList = state<UploadItem[]>([])
  let disposed = false
  let timer: ReturnType<typeof setTimeout> | undefined
  let uploadController: AbortController | undefined
  let issueController: AbortController | undefined
  let polling = false
  const base = () => `${projectPath(props.project.id)}/imports`
  const importTime = (value: string) =>
    new Date(value).toLocaleString('zh-CN', {
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      hour12: false,
    })
  function choose(files: UploadItem[]) {
    if (uploading.value) return
    if (files.length > 5000) {
      error.value = '每个批次最多选择 5000 张图片。'
      return
    }
    fileList.value = files
    selected.value = files.flatMap((item) => (item.file ? [item.file] : []))
    error.value = ''
    uploadErrors.value = []
    if (!name.value)
      name.value = `图片导入 ${new Date().toLocaleString('zh-CN', { hour12: false })}`
  }
  async function refresh() {
    if (disposed || polling) return
    polling = true
    clearTimeout(timer)
    try {
      const result = await request<ImportBatch[]>(base())
      if (disposed) return
      if (JSON.stringify(batches.value) !== JSON.stringify(result)) props.onChanged?.()
      batches.value = result
      loaded.value = true
      loadError.value = ''
    } catch (cause) {
      if (!disposed) loadError.value = message(cause)
    } finally {
      polling = false
      if (!disposed) {
        const active =
          uploading.value ||
          videoBusy.value ||
          batches.value.some((batch) => ['uploading', 'queued', 'running'].includes(batch.state))
        timer = setTimeout(() => void refresh(), active || loadError.value ? 1500 : 15000)
      }
    }
  }
  async function start() {
    if (!selected.value.length || uploading.value) return
    uploading.value = true
    error.value = ''
    uploadErrors.value = []
    sent.value = 0
    phase.value = 'preparing'
    currentFile.value = null
    filePercentage.value = 0
    transferred.value = 0
    uploadController = new AbortController()
    try {
      const batch = await request<ImportBatch>(base(), {
        method: 'POST',
        body: JSON.stringify({ name: name.value.trim() }),
      })
      activeUpload.value = batch
      let accepted = 0
      for (const file of selected.value) {
        if (uploadController.signal.aborted || disposed) break
        phase.value = 'uploading'
        currentFile.value = file
        filePercentage.value = 0
        transferred.value = 0
        try {
          if (file.size > 25 * 1024 * 1024) throw new Error('超过 25 MB 限制')
          await uploadFile(
            `${base()}/${batch.id}/files/${crypto.randomUUID()}?filename=${encodeURIComponent(file.name)}`,
            file,
            uploadController.signal,
            (value, loaded) => {
              filePercentage.value = value
              transferred.value = Math.min(loaded, file.size)
            },
            120000,
          )
          accepted++
        } catch (cause) {
          if (uploadController.signal.aborted || disposed) break
          uploadErrors.value.push(`${file.name}：${message(cause)}`)
        }
        sent.value++
        filePercentage.value = 0
      }
      if (disposed) return
      phase.value = 'submitting'
      if (uploadController.signal.aborted || !accepted)
        await request(`${base()}/${batch.id}/cancel`, { method: 'POST' })
      else await request(`${base()}/${batch.id}/submit`, { method: 'POST' })
      selected.value = []
      name.value = ''
      fileList.value = []
      notices.success(
        uploadController.signal.aborted || !accepted ? '上传已停止' : '上传完成，正在后台处理',
      )
      await refresh()
    } catch (cause) {
      if (!disposed)
        error.value = `${message(cause)} 已接收的文件保存在导入记录中，可在那里继续处理或取消。`
    } finally {
      uploading.value = false
      activeUpload.value = null
    }
  }
  async function action(batch: ImportBatch, command: 'submit' | 'cancel') {
    handling.value = batch.id
    error.value = ''
    try {
      await request(`${base()}/${batch.id}/${command}`, { method: 'POST' })
      await refresh()
    } catch (cause) {
      error.value = message(cause)
    } finally {
      handling.value = ''
    }
  }
  async function showIssues(batch: ImportBatch, page = 1) {
    issueController?.abort()
    const current = new AbortController()
    issueController = current
    issueLoading.value = true
    issueBatch.value = batch
    issuePage.value = page
    issueError.value = ''
    issues.value = []
    try {
      const result = await request<{ items: ImportIssue[]; total: number }>(
        `${base()}/${batch.id}/issues?page=${page}&page_size=${issuePageSize.value}`,
        { signal: current.signal },
      )
      if (!current.signal.aborted && issueBatch.value?.id === batch.id) {
        issues.value = result.items
        issueTotal.value = result.total
      }
    } catch (cause) {
      if (!current.signal.aborted) issueError.value = message(cause)
    } finally {
      if (!current.signal.aborted) issueLoading.value = false
    }
  }
  afterMount(refresh)
  onDispose(() => {
    disposed = true
    clearTimeout(timer)
    uploadController?.abort()
    issueController?.abort()
  })
  const bindings = {
    error,
    loadError,
    mode,
    wide,
    videoBusy,
    uploading,
    activeVideoId,
    phase,
    selected,
    sent,
    filePercentage,
    name,
    uploadErrors,
    currentFile,
    transferred,
    fileList,
    selectedSize,
    batches,
    activeCount,
    issuesOnly,
    issueCount,
    loaded,
    displayBatches,
    handling,
    activeUpload,
    issueBatch,
    issueError,
    issues,
    issuePage,
    issuePageSize,
    issueTotal,
    issueLoading,
  }
  return () => {
    const error = bindings.error.value
    const loadError = bindings.loadError.value

    const mode = bindings.mode.value
    const wide = bindings.wide.value
    const videoBusy = bindings.videoBusy.value
    const uploading = bindings.uploading.value
    const activeVideoId = bindings.activeVideoId.value
    const phase = bindings.phase.value
    const selected = bindings.selected.value
    const sent = bindings.sent.value
    const filePercentage = bindings.filePercentage.value

    const name = bindings.name.value
    const uploadErrors = bindings.uploadErrors.value
    const currentFile = bindings.currentFile.value
    const transferred = bindings.transferred.value
    const fileList = bindings.fileList.value
    const selectedSize = bindings.selectedSize.value

    const batches = bindings.batches.value
    const activeCount = bindings.activeCount.value
    const issuesOnly = bindings.issuesOnly.value
    const issueCount = bindings.issueCount.value
    const loaded = bindings.loaded.value
    const displayBatches = bindings.displayBatches.value

    const page = Math.min(
      recordPage.value,
      Math.max(1, Math.ceil(displayBatches.length / recordSize.value)),
    )
    const visibleBatches = displayBatches.slice(
      (page - 1) * recordSize.value,
      page * recordSize.value,
    )
    const handling = bindings.handling.value
    const activeUpload = bindings.activeUpload.value

    const issueBatch = bindings.issueBatch.value
    const issueError = bindings.issueError.value
    const issues = bindings.issues.value
    const issuePage = bindings.issuePage.value
    const issuePageSize = bindings.issuePageSize.value
    const issueTotal = bindings.issueTotal.value
    const issueLoading = bindings.issueLoading.value
    const { project } = props
    return (
      <>
        <Flex vertical gap="middle">
          {error ? <Alert type="error" showIcon role="alert" message={error} /> : null}
          {loadError ? (
            <Alert
              type="error"
              showIcon
              role="alert"
              message={loadError}
              action={
                <Button size="small" onClick={refresh}>
                  重试
                </Button>
              }
            />
          ) : null}
          <Row gutter={[16, 16]} align="top">
            {!(project.archived || !runsModels(project)) ? (
              <Col
                xs={24}
                lg={10}
                xl={9}
                style={{
                  minWidth: 0,
                  // ProLayout 在 mix 布局下有 56px 的固定全局头，吸顶偏移要让开它
                  position: wide ? 'sticky' : undefined,
                  top: wide ? 72 : undefined,
                }}
              >
                <Card size="small" aria-label="导入数据">
                  <Flex vertical gap="middle">
                    <Flex wrap gap="small" align="center" justify="space-between">
                      <Typography.Title level={5} style={{ marginBlock: 0 }}>
                        添加素材
                      </Typography.Title>
                      <Segmented
                        aria-label="导入方式"
                        value={mode}
                        disabled={uploading || videoBusy}
                        options={[
                          { label: '图片导入', value: 'images', icon: <FileImage size={15} /> },
                          { label: '视频抽帧', value: 'video', icon: <Film size={15} /> },
                        ]}
                        onChange={(value) => {
                          bindings.mode.value = value as 'images' | 'video'
                        }}
                      />
                    </Flex>
                    {!(project.archived || !runsModels(project)) && mode === 'video' ? (
                      <VideoImportPanel
                        projectId={project.id}
                        onChanged={refresh}
                        onBusy={(event) => {
                          bindings.videoBusy.value = event
                        }}
                        onActiveBatch={(event) => {
                          bindings.activeVideoId.value = event
                        }}
                      />
                    ) : null}
                    {!(project.archived || !runsModels(project)) && mode === 'images' ? (
                      <Flex vertical gap="middle">
                        {uploading ? (
                          <ImportProgress
                            steps={['上传图片', '图片入库']}
                            step={0}
                            title={
                              phase === 'preparing'
                                ? '正在创建导入任务'
                                : phase === 'submitting'
                                  ? '正在确认上传结果'
                                  : '正在上传图片'
                            }
                            percentage={
                              phase === 'uploading'
                                ? Math.floor(
                                    ((sent + filePercentage / 100) / Math.max(selected.length, 1)) *
                                      100,
                                  )
                                : null
                            }
                            detail={
                              phase === 'uploading'
                                ? `已处理 ${sent} / ${selected.length} 张 · 上传失败 ${uploadErrors.length} 张 · 当前文件 ${currentFile?.name}（${byteLabel(transferred)} / ${byteLabel(currentFile?.size ?? 0)}），请保持当前页面打开`
                                : '请保持当前页面打开，提交后可在下方查看后台处理进度。'
                            }
                          />
                        ) : null}
                        <Upload.Dragger
                          aria-label="选择导入图片"
                          multiple
                          accept="image/jpeg,image/png,image/bmp,image/webp"
                          disabled={uploading}
                          showUploadList={false}
                          fileList={[]}
                          beforeUpload={(file, batch) => {
                            if (file === batch[0]) {
                              const items = batch.map((item) => ({
                                file: item,
                                id: item.uid,
                                name: item.name,
                              }))
                              choose(fileList.concat(items))
                            }
                            return Upload.LIST_IGNORE
                          }}
                        >
                          <Flex vertical align="center" gap="small" aria-label="选择或拖放图片">
                            <UploadCloud size={32} strokeWidth={1.4} />
                            <strong>
                              {selected.length
                                ? `已选择 ${selected.length.toLocaleString()} 张图片`
                                : '拖放图片到这里，或点击选择'}
                            </strong>
                            <Typography.Text type="secondary">
                              JPEG / PNG / BMP / WebP · 单张不超过 25 MB · 每批最多 5000 张
                            </Typography.Text>
                          </Flex>
                        </Upload.Dragger>
                        {selected.length ? (
                          <Flex
                            wrap
                            gap="small"
                            align="flex-end"
                            component="form"
                            onSubmit={(event) => {
                              event.preventDefault()
                              start()
                            }}
                          >
                            <Flex vertical gap={4} style={{ flex: '1 1 200px', minWidth: 0 }}>
                              <label htmlFor="batch-name">批次名称</label>
                              <Input
                                id="batch-name"
                                aria-label="批次名称"
                                value={name}
                                maxLength={100}
                                disabled={uploading}
                                onChange={(event) => {
                                  bindings.name.value = event.target.value
                                }}
                              />
                            </Flex>
                            <Typography.Text type="secondary">
                              共 {byteLabel(selectedSize)}
                            </Typography.Text>
                            {!uploading ? (
                              <Button
                                htmlType="submit"
                                type="primary"
                                icon={<UploadCloud size={16} />}
                                disabled={!name.trim()}
                              >
                                开始导入
                              </Button>
                            ) : (
                              <Button
                                htmlType="button"
                                icon={<X size={16} />}
                                onClick={() => {
                                  uploadController?.abort()
                                }}
                              >
                                停止上传
                              </Button>
                            )}
                          </Flex>
                        ) : null}
                        {uploadErrors.length ? (
                          <Flex vertical gap={4}>
                            <Typography.Text strong>
                              {uploadErrors.length} 个文件上传失败，可重新选择后导入
                            </Typography.Text>
                            <ul style={{ margin: 0, paddingInlineStart: 20 }}>
                              {(uploadErrors.slice(0, 20) ?? []).map((item, index) => (
                                <li key={index}>{item}</li>
                              ))}
                            </ul>
                            {uploadErrors.length > 20 ? (
                              <Typography.Text type="secondary">
                                仅显示前 20 条上传错误。
                              </Typography.Text>
                            ) : null}
                          </Flex>
                        ) : null}
                      </Flex>
                    ) : null}
                  </Flex>
                </Card>
              </Col>
            ) : null}
            <Col xs={24} lg={14} xl={15} style={{ minWidth: 0 }}>
              <section aria-label="导入批次记录">
                <Flex align="center" justify="space-between" wrap gap="middle">
                  <div>
                    <Typography.Title level={5} style={{ marginBlock: 0 }}>
                      批次记录 {batches.length}
                    </Typography.Title>
                    <Typography.Text type="secondary">
                      最近 50 个批次，进行中的任务排在前面。
                    </Typography.Text>
                  </div>
                  <Flex wrap gap="small" align="center">
                    {activeCount ? <Tag color="processing">{activeCount} 个任务进行中</Tag> : null}
                    {batches.length ? (
                      <Button
                        size="small"
                        aria-pressed={issuesOnly}
                        type={issuesOnly ? 'primary' : 'default'}
                        onClick={() => {
                          recordPage.value = 1
                          bindings.issuesOnly.value = !issuesOnly
                        }}
                      >
                        只看重复或失败（{issueCount}）
                      </Button>
                    ) : null}
                    <Button size="small" icon={<RefreshCw size={14} />} onClick={refresh}>
                      刷新记录
                    </Button>
                  </Flex>
                </Flex>
                {!loaded && !loadError ? (
                  <Flex vertical gap="small" style={{ marginBlockStart: 12 }}>
                    {[0, 1, 2].map((index) => (
                      <Card key={index} size="small">
                        <Skeleton active title={{ width: '40%' }} paragraph={{ rows: 2 }} />
                      </Card>
                    ))}
                  </Flex>
                ) : !batches.length ? (
                  <Card size="small" style={{ marginBlockStart: 12 }}>
                    <Flex vertical align="center" gap="small" style={{ paddingBlock: 24 }}>
                      <FileImage size={32} color="var(--ant-color-text-quaternary)" />
                      <Typography.Title level={4} style={{ marginBlock: 0 }}>
                        暂无导入记录
                      </Typography.Title>
                      <Typography.Text type="secondary">
                        导入的图片会按批次保留来源与处理结果。
                      </Typography.Text>
                    </Flex>
                  </Card>
                ) : !displayBatches.length ? (
                  <Typography.Paragraph type="secondary" style={{ marginBlockStart: 12 }}>
                    最近批次中没有重复或失败记录。
                  </Typography.Paragraph>
                ) : (
                  <Flex vertical gap="small" aria-label="导入批次" style={{ marginBlockStart: 12 }}>
                    {visibleBatches.map((batch) => (
                      <Card size="small" key={batch.id}>
                        <Flex vertical gap="small">
                          <Flex align="flex-start" justify="space-between" wrap gap="small">
                            <Flex gap="small" style={{ minWidth: 0, flex: '1 1 240px' }}>
                              <span style={{ flexShrink: 0, marginBlockStart: 2 }}>
                                {batch.video ? <Film size={18} /> : <FileImage size={18} />}
                              </span>
                              <Flex vertical gap={2} style={{ minWidth: 0 }}>
                                <Typography.Text strong ellipsis title={batch.name}>
                                  {batch.name}
                                </Typography.Text>
                                <Typography.Text type="secondary">
                                  {importTime(batch.created_at)}
                                  {' · '}
                                  {batch.video ? '视频抽帧' : '图片导入'}
                                  {' · '}
                                  {batch.video?.status === 'pending' ? '已抽取' : '共'}
                                  {batch.total}
                                  {' 张'}
                                </Typography.Text>
                                {batch.video ? (
                                  <Typography.Text
                                    type="secondary"
                                    ellipsis
                                    title={batch.video.filename}
                                  >
                                    {batch.video.filename || '视频待上传'}
                                    {' · 每 '}
                                    {batch.video.interval_seconds}
                                    {' 秒一张 · '}
                                    {batch.video.start_seconds}
                                    {' 秒至 '}
                                    {batch.video.end_seconds === null
                                      ? '视频结尾'
                                      : `${batch.video.end_seconds} 秒`}
                                  </Typography.Text>
                                ) : null}
                              </Flex>
                            </Flex>
                            <Tag
                              color={
                                batch.state === 'failed'
                                  ? 'error'
                                  : batch.state === 'completed'
                                    ? batch.failed
                                      ? 'warning'
                                      : 'success'
                                    : activeImport(batch)
                                      ? 'processing'
                                      : 'default'
                              }
                            >
                              {batch.video && batch.state === 'running'
                                ? batch.video.status === 'pending'
                                  ? '正在抽帧'
                                  : '图片入库中'
                                : labels[batch.state]}
                            </Tag>
                          </Flex>
                          <Flex align="center" justify="space-between" wrap gap="small">
                            <Space size="middle">
                              <Typography.Text type="secondary">
                                成功 <Typography.Text strong>{batch.succeeded}</Typography.Text>
                              </Typography.Text>
                              <Typography.Text type="secondary">
                                重复 <Typography.Text strong>{batch.duplicate}</Typography.Text>
                              </Typography.Text>
                              <Typography.Text type="secondary">
                                失败 <Typography.Text strong>{batch.failed}</Typography.Text>
                              </Typography.Text>
                            </Space>
                            <Flex wrap gap="small" align="center">
                              {batch.duplicate || batch.failed ? (
                                <Button
                                  type="link"
                                  size="small"
                                  onClick={() => {
                                    showIssues(batch)
                                  }}
                                >
                                  查看明细
                                </Button>
                              ) : null}
                              {batch.state === 'uploading' &&
                              (batch.total || batch.video?.sha256) &&
                              !(project.archived || !runsModels(project)) ? (
                                <Button
                                  size="small"
                                  disabled={
                                    handling === batch.id ||
                                    activeUpload?.id === batch.id ||
                                    activeVideoId === batch.id
                                  }
                                  onClick={() => {
                                    action(batch, 'submit')
                                  }}
                                >
                                  处理已上传文件
                                </Button>
                              ) : null}
                              {['uploading', 'queued', 'running'].includes(batch.state) &&
                              !(project.archived || !runsModels(project)) ? (
                                <Button
                                  size="small"
                                  disabled={
                                    handling === batch.id ||
                                    activeUpload?.id === batch.id ||
                                    activeVideoId === batch.id
                                  }
                                  onClick={() => {
                                    action(batch, 'cancel')
                                  }}
                                >
                                  取消批次
                                </Button>
                              ) : null}
                              {batch.succeeded ? (
                                <RouteLink
                                  to={{
                                    path: `/projects/${project.id}/images`,
                                    query: { batch: batch.id },
                                  }}
                                >
                                  {({ href, navigate }) => (
                                    <Button type="link" size="small" href={href} onClick={navigate}>
                                      查看图片
                                    </Button>
                                  )}
                                </RouteLink>
                              ) : null}
                            </Flex>
                          </Flex>
                          {batch.video?.error ? (
                            <Alert
                              type="error"
                              showIcon
                              message={`${batch.video.error}。已成功入库的图片会保留，可调整参数后新建批次重试。`}
                            />
                          ) : null}
                          {activeImport(batch) &&
                          activeUpload?.id !== batch.id &&
                          activeVideoId !== batch.id ? (
                            <ImportProgress {...batchProgress(batch)} />
                          ) : null}
                        </Flex>
                      </Card>
                    ))}
                  </Flex>
                )}
                {displayBatches.length > 0 && (
                  <PagePagination
                    page={page}
                    pageSize={recordSize.value}
                    total={displayBatches.length}
                    onChange={(value) => {
                      recordPage.value = value
                    }}
                    onSizeChange={(size) => {
                      recordSize.value = size
                      recordPage.value = 1
                    }}
                  />
                )}
              </section>
            </Col>
          </Row>
          {issueBatch ? (
            <AppDialog
              title="导入明细"
              wide
              onClose={() => {
                bindings.issueBatch.value = null
              }}
            >
              <Flex vertical gap="middle">
                <Typography.Text strong>{issueBatch.name}</Typography.Text>
                {issueError ? (
                  <Alert type="error" showIcon role="alert" message={issueError} />
                ) : null}
                <Table<ImportIssue>
                  size="small"
                  rowKey="id"
                  pagination={false}
                  scroll={{ x: 'max-content' }}
                  dataSource={issues ?? []}
                  columns={[
                    { title: '文件名称', dataIndex: 'filename', key: 'filename' },
                    {
                      title: '结果',
                      dataIndex: 'state',
                      key: 'state',
                      render: (state: ImportIssue['state']) =>
                        state === 'duplicate' ? '重复' : '失败',
                    },
                    { title: '原因', dataIndex: 'error', key: 'error' },
                  ]}
                />
                <PagePagination
                  page={issuePage}
                  pageSize={issuePageSize}
                  total={issueTotal}
                  busy={issueLoading}
                  onChange={(event) => {
                    showIssues(issueBatch!, event)
                  }}
                  onSizeChange={(event) => {
                    bindings.issuePageSize.value = event
                    showIssues(issueBatch!, 1)
                  }}
                />
              </Flex>
            </AppDialog>
          ) : null}
        </Flex>
      </>
    )
  }
})
