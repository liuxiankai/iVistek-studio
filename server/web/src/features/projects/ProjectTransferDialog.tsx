import { Upload } from 'antd'
import { Typography } from 'antd'
import { Download, FileArchive, Upload as UploadIcon } from 'lucide-react'
import AppDialog from '../../components/AppDialog'
import { ActionButton, AlertBox, ProgressBar, TextInput } from '../../components/controls'
import { message, request } from '../../lib/http'
import { RouteLink } from '../../lib/navigation'
import { uploadFile } from '../../lib/upload'
import { derive, observe, onDispose, state, view } from '../../lib/viewModel'
import type { Project } from './api'
interface Transfer {
  id: string
  direction: 'import' | 'export'
  project_id: string
  name: string
  state: 'uploading' | 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled' | 'expired'
  completed: number
  total: number
  error: string
  cancel_requested: number
}
type Props = { project?: Project } & {
  onClose?: (...args: []) => void
  onChanged?: (...args: []) => void
}
export default view<Props>((props) => {
  const name = state(''),
    file = state<File>(),
    busy = state(false),
    error = state(''),
    historyError = state('')
  const jobs = state<Transfer[]>([]),
    uploadProgress = state(0),
    uploading = state(false)
  const requestId = state(crypto.randomUUID())
  const active = new Set(['uploading', 'queued', 'running'])
  const visibleJobs = derive(() =>
    props.project
      ? jobs.value.filter(
          (job) => job.direction === 'export' && job.project_id === props.project!.id,
        )
      : jobs.value,
  )
  const labels = {
    uploading: '等待上传',
    queued: '等待处理',
    running: '处理中',
    succeeded: '已完成',
    failed: '失败',
    cancelled: '已取消',
    expired: '文件已过期',
  }
  let disposed = false,
    timer: ReturnType<typeof setTimeout> | undefined
  const controller = new AbortController()
  let uploadController: AbortController | undefined
  let historyGeneration = 0
  const seen = new Set<string>()
  async function refresh() {
    const generation = ++historyGeneration
    clearTimeout(timer)
    try {
      const values = await request<Transfer[]>('/project-transfers', { signal: controller.signal })
      if (disposed || generation !== historyGeneration) return
      for (const job of values) {
        if (job.state === 'succeeded' && job.direction === 'import' && !seen.has(job.id))
          props.onChanged?.()
        if (job.state === 'succeeded') seen.add(job.id)
      }
      jobs.value = values
      historyError.value = ''
    } catch (cause) {
      if (!disposed && generation === historyGeneration) historyError.value = message(cause)
    } finally {
      if (!disposed && generation === historyGeneration)
        timer = setTimeout(() => void refresh(), 1500)
    }
  }
  function choose(selected: File) {
    file.value = selected
    if (file.value && !name.value) name.value = file.value.name.replace(/\.zip$/i, '').slice(0, 80)
  }
  observe([name, file], () => {
    requestId.value = crypto.randomUUID()
    error.value = ''
  })
  async function start() {
    if (busy.value) return
    if (!props.project && (!file.value || !name.value.trim())) return
    if (file.value && file.value.size > 8 * 1024 ** 3) {
      error.value = '项目包不能超过 8 GB'
      return
    }
    busy.value = true
    error.value = ''
    try {
      const job = await request<Transfer>('/project-transfers', {
        method: 'POST',
        signal: controller.signal,
        body: JSON.stringify({
          request_id: requestId.value,
          direction: props.project ? 'export' : 'import',
          project_id: props.project?.id ?? null,
          name: props.project ? '' : name.value.trim(),
        }),
      })
      if (!props.project && file.value && job.state === 'uploading') {
        uploading.value = true
        uploadProgress.value = 0
        uploadController = new AbortController()
        await uploadFile(
          `/project-transfers/${job.id}/file`,
          file.value,
          uploadController.signal,
          (percentage) => {
            uploadProgress.value = percentage
          },
        )
      }
      requestId.value = crypto.randomUUID()
      await refresh()
    } catch (cause) {
      if (!disposed) error.value = message(cause)
    } finally {
      busy.value = false
      uploading.value = false
    }
  }
  async function cancel(job: Transfer) {
    try {
      await request(`/project-transfers/${job.id}/cancel`, {
        method: 'POST',
        signal: controller.signal,
      })
      await refresh()
    } catch (cause) {
      if (!disposed) error.value = message(cause)
    }
  }
  void refresh()
  onDispose(() => {
    disposed = true
    clearTimeout(timer)
    controller.abort()
    uploadController?.abort()
  })
  const bindings = { busy, name, error, uploading, uploadProgress, file, historyError, visibleJobs }
  return () => {
    const busy = bindings.busy.value
    const name = bindings.name.value
    const error = bindings.error.value
    const uploading = bindings.uploading.value
    const uploadProgress = bindings.uploadProgress.value

    const file = bindings.file.value
    const historyError = bindings.historyError.value
    const visibleJobs = bindings.visibleJobs.value

    const { project } = props
    return (
      <>
        <AppDialog
          title={project ? '导出项目' : '导入项目'}
          busy={busy}
          onClose={() => {
            props.onClose?.()
          }}
        >
          <div>
            <div>
              <FileArchive size={28} strokeWidth={1.5} />
              <div>
                <strong>{project?.name || '迁移项目数据'}</strong>
                <p>{'类别、原始图片和标注，保留无目标状态与抽帧顺序。'}</p>
              </div>
            </div>
            <p>{' 不包含模型、训练记录和数据集版本。导入会创建独立的新项目，不覆盖现有数据。 '}</p>
            {!project ? (
              <>
                <label>
                  {'项目文件包'}
                  <Upload
                    accept=".zip,application/zip"
                    disabled={busy}
                    aria-label="项目文件包"
                    showUploadList={false}
                    beforeUpload={(selected) => {
                      choose(selected)
                      return Upload.LIST_IGNORE
                    }}
                  >
                    <ActionButton disabled={busy}>{file?.name || '选择项目文件包'}</ActionButton>
                  </Upload>
                </label>
                <label>
                  {'新项目名称'}
                  <TextInput
                    value={name}
                    onUpdateValue={(value) => {
                      bindings.name.value = value
                    }}
                    maxLength={80}
                    disabled={busy}
                    placeholder="输入导入后的项目名称"
                    inputProps={{ 'aria-label': '新项目名称' }}
                  />
                </label>
                <p>{'请选择本平台导出的 ZIP 项目包，最大 8 GB、20,000 张图片。'}</p>
              </>
            ) : null}
            {error ? (
              <AlertBox type="error" showIcon={false} role="alert">
                {error}
              </AlertBox>
            ) : null}
            {uploading ? (
              <div role="status">
                <span>
                  {uploadProgress === 100
                    ? '上传完成，等待服务端确认…'
                    : `正在上传 ${uploadProgress}%`}
                </span>
                <ProgressBar type="line" percentage={uploadProgress} showIndicator={false} />
                <ActionButton
                  size="small"
                  onClick={() => {
                    uploadController?.abort()
                  }}
                >
                  {'停止上传'}
                </ActionButton>
              </div>
            ) : null}
            <div>
              <ActionButton
                type="primary"
                loading={busy}
                disabled={!project && (!file || !name.trim())}
                onClick={start}
              >
                {project ? <Download size={16} /> : <UploadIcon size={16} />}
                {project ? '生成项目包' : '上传并导入'}
              </ActionButton>
            </div>
            <div>
              <Typography.Title level={5} style={{ marginBlock: 0 }}>
                {'最近传输'}
              </Typography.Title>
              <p>{' 上传完成后可关闭窗口，后台继续处理。导出文件保留 24 小时，可在此下载。 '}</p>
              {historyError ? (
                <AlertBox type="warning" showIcon={false}>
                  {historyError}
                  <ActionButton size="small" onClick={refresh}>
                    {'刷新'}
                  </ActionButton>
                </AlertBox>
              ) : null}
              {!visibleJobs.length ? <p>{'暂无传输任务'}</p> : null}
              {(visibleJobs ?? []).map((job) => (
                <article key={job.id}>
                  <div>
                    <strong>{job.name}</strong>
                    <span>
                      {job.direction === 'import' ? '导入' : '导出'}
                      {' · '}
                      {labels[job.state]}
                    </span>
                  </div>
                  {job.state === 'running' ? (
                    <>
                      <ProgressBar
                        type="line"
                        percentage={job.total ? Math.floor((job.completed / job.total) * 100) : 0}
                        processing={true}
                        showIndicator={false}
                      />
                      <Typography.Text type="secondary">
                        {job.completed}
                        {' / '}
                        {job.total}
                        {' 张 · '}
                        {job.completed === job.total
                          ? '校验清单 / 完成入库'
                          : job.direction === 'import'
                            ? '校验图片与标注'
                            : '写入原图'}
                      </Typography.Text>
                    </>
                  ) : null}
                  {job.error ? <p>{job.error}</p> : null}
                  <div>
                    {job.state === 'succeeded' && job.direction === 'export' ? (
                      <ActionButton
                        tag="a"
                        href={`/api/project-transfers/${job.id}/download`}
                        size="small"
                      >
                        {'下载项目包'}
                      </ActionButton>
                    ) : null}
                    {job.state === 'succeeded' && job.direction === 'import' ? (
                      <RouteLink
                        to={`/projects/${job.project_id}/images`}
                        onClick={() => {
                          props.onClose?.()
                        }}
                      >
                        {'打开项目'}
                      </RouteLink>
                    ) : null}
                    {active.has(job.state) ? (
                      <ActionButton
                        size="small"
                        disabled={!!job.cancel_requested || busy}
                        onClick={() => {
                          cancel(job)
                        }}
                      >
                        {job.cancel_requested ? '正在取消' : '取消任务'}
                      </ActionButton>
                    ) : null}
                  </div>
                </article>
              ))}
            </div>
          </div>
        </AppDialog>
      </>
    )
  }
})
