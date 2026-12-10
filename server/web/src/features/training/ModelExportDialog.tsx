import { Disclosure } from '../../components/Disclosure'
import { Flex, Typography } from 'antd'
import { Download, RefreshCw } from 'lucide-react'
import AppDialog from '../../components/AppDialog'
import {
  ActionButton,
  AlertBox,
  NumberInput,
  StatusTag,
  SwitchInput,
} from '../../components/controls'
import PagePagination from '../../components/PagePagination'
import { message, request } from '../../lib/http'
import { afterMount, derive, onDispose, state, view } from '../../lib/viewModel'
import { dateLabel, type Page, type Project, projectPath } from '../projects/api'
import { exportStateLabels, type ModelExport, type ModelVersion, terminal } from './api'
type Props = { project: Project; model: ModelVersion } & { onClose?: (...args: []) => void }
export default view<Props>((props) => {
  const base = `${projectPath(props.project.id)}/models/${props.model.id}/exports`
  const imageSize = state<number | null>(props.model.image_size ?? 640)
  const dynamic = state(false),
    busy = state(false),
    loading = state(false)
  const error = state(''),
    loadError = state(''),
    items = state<ModelExport[]>([])
  const page = state(1),
    pageSize = state(20),
    total = state(0)
  const controller = new AbortController()
  let timer: ReturnType<typeof setTimeout> | undefined
  let submission: { request_id: string; image_size: number; dynamic: boolean } | undefined
  const valid = derive(
    () =>
      imageSize.value !== null &&
      imageSize.value >= 64 &&
      imageSize.value <= 1280 &&
      imageSize.value % 32 === 0,
  )
  async function load() {
    if (loading.value || controller.signal.aborted) return
    loading.value = true
    try {
      const result = await request<Page<ModelExport>>(
        `${base}?page=${page.value}&page_size=${pageSize.value}`,
        {
          signal: controller.signal,
        },
      )
      items.value = result.items
      total.value = result.total
      loadError.value = ''
    } catch (cause) {
      if (!controller.signal.aborted) loadError.value = message(cause)
    } finally {
      loading.value = false
    }
  }
  function schedule() {
    timer = setTimeout(async () => {
      if (!document.hidden) await load()
      if (!controller.signal.aborted) schedule()
    }, 2000)
  }
  async function submit() {
    if (busy.value || !valid.value || imageSize.value === null) return
    busy.value = true
    error.value = ''
    if (
      !submission ||
      submission.image_size !== imageSize.value ||
      submission.dynamic !== dynamic.value
    ) {
      submission = {
        request_id: crypto.randomUUID(),
        image_size: imageSize.value,
        dynamic: dynamic.value,
      }
    }
    try {
      const job = await request<ModelExport>(base, {
        method: 'POST',
        body: JSON.stringify(submission),
        signal: controller.signal,
      })
      submission = undefined
      page.value = 1
      items.value = [job, ...items.value.filter((item) => item.id !== job.id)].slice(0, 20)
      await load()
    } catch (cause) {
      if (!controller.signal.aborted) error.value = message(cause)
    } finally {
      busy.value = false
    }
  }
  async function cancel(job: ModelExport) {
    if (busy.value) return
    busy.value = true
    error.value = ''
    try {
      const updated = await request<ModelExport>(`${base}/${job.id}/cancel`, {
        method: 'POST',
        signal: controller.signal,
      })
      items.value = items.value.map((item) => (item.id === job.id ? updated : item))
      await load()
    } catch (cause) {
      if (!controller.signal.aborted) error.value = message(cause)
    } finally {
      busy.value = false
    }
  }
  async function changePage(value: number) {
    page.value = value
    await load()
  }
  afterMount(async () => {
    await load()
    schedule()
  })
  onDispose(() => {
    controller.abort()
    clearTimeout(timer)
  })
  const bindings = {
    busy,
    imageSize,
    dynamic,
    valid,
    error,
    loading,
    loadError,
    items,
    total,
    page,
    pageSize,
  }
  return () => {
    const busy = bindings.busy.value
    const imageSize = bindings.imageSize.value
    const dynamic = bindings.dynamic.value
    const valid = bindings.valid.value
    const error = bindings.error.value
    const loading = bindings.loading.value
    const loadError = bindings.loadError.value
    const items = bindings.items.value

    const total = bindings.total.value
    const page = bindings.page.value
    const pageSize = bindings.pageSize.value
    const { model, project } = props
    return (
      <>
        <AppDialog
          title="导出 ONNX"
          busy={busy}
          wide
          onClose={() => {
            props.onClose?.()
          }}
        >
          <Flex vertical gap="middle">
            <div>
              <Typography.Title level={5} style={{ marginBlock: 0 }}>
                {model.name}
              </Typography.Title>
              <p>{'导出用于外部部署的 ONNX 文件。关闭此窗口后，后台任务仍会继续。'}</p>
            </div>
            <AlertBox type="info" showIcon={false}>
              {
                '使用 FP32、opset 17，默认单张图片输入。任务与训练共用队列，轮到后开始转换；保留原模型的输出格式。'
              }
            </AlertBox>
            {!project.archived ? (
              <div>
                <Flex component="label" vertical gap={4}>
                  <span>{'输入尺寸'}</span>
                  <NumberInput
                    value={imageSize}
                    onUpdateValue={(value) => {
                      bindings.imageSize.value = value
                    }}
                    min={64}
                    max={1280}
                    step={32}
                    disabled={busy}
                    inputProps={{ 'aria-label': '输入尺寸' }}
                  />
                  <Typography.Text type="secondary">
                    {'正方形边长，需为 32 的倍数；默认沿用训练尺寸。'}
                  </Typography.Text>
                </Flex>
                <div>
                  <span>{'动态输入尺寸'}</span>
                  <SwitchInput
                    value={dynamic}
                    onUpdateValue={(value) => {
                      bindings.dynamic.value = value
                    }}
                    disabled={busy}
                    aria-label="动态输入尺寸"
                  />
                  <Typography.Text type="secondary">
                    {'开启后支持可变批次和图像尺寸，接入端仍需按模型要求预处理。'}
                  </Typography.Text>
                </div>
                <ActionButton
                  type="primary"
                  loading={busy}
                  disabled={!valid || busy}
                  onClick={submit}
                >
                  {'开始导出'}
                </ActionButton>
              </div>
            ) : null}
            {error ? (
              <AlertBox type="error" showIcon={false} role="alert">
                {error}
              </AlertBox>
            ) : null}
            <Flex align="center" justify="space-between" wrap gap="middle">
              <Typography.Title level={5} style={{ marginBlock: 0 }}>
                {'导出记录'}
              </Typography.Title>
              <ActionButton size="small" loading={loading} onClick={load}>
                <RefreshCw size={14} />
                {'刷新记录'}
              </ActionButton>
            </Flex>
            {loadError ? (
              <AlertBox type="warning" showIcon={false} role="alert">
                {loadError}
              </AlertBox>
            ) : null}
            {!items.length && !loading ? <p>{'暂无导出记录。完成后可在这里下载文件。'}</p> : null}
            {(items ?? []).map((job) => (
              <article key={job.id}>
                <div>
                  <div>
                    <StatusTag
                      size="small"
                      bordered={false}
                      type={
                        job.state === 'succeeded'
                          ? 'success'
                          : job.state === 'failed'
                            ? 'error'
                            : 'default'
                      }
                    >
                      {job.cancel_requested && !terminal.has(job.state)
                        ? '等待取消确认'
                        : exportStateLabels[job.state]}
                    </StatusTag>
                    <span>
                      {job.options.image_size}
                      {' × '}
                      {job.options.image_size}
                      {' · '}
                      {job.options.dynamic ? '动态输入' : '固定输入'}
                    </span>
                  </div>
                  {job.state === 'succeeded' ? (
                    <ActionButton tag="a" href={`/api${base}/${job.id}/download`}>
                      <Download size={14} />
                      {'下载 ONNX'}
                    </ActionButton>
                  ) : !terminal.has(job.state) ? (
                    <ActionButton
                      disabled={busy || job.cancel_requested}
                      onClick={() => {
                        cancel(job)
                      }}
                    >
                      {'取消导出'}
                    </ActionButton>
                  ) : null}
                </div>
                <p>
                  {dateLabel(job.created_at)}
                  {job.size_bytes ? (
                    <>
                      {' · '}
                      {(job.size_bytes / 1024 ** 2).toFixed(1)}
                      {' MB'}
                    </>
                  ) : null}
                </p>
                {job.state === 'queued' ? <p>{'等待前面的训练或导出任务完成。'}</p> : null}
                {job.error ? (
                  <AlertBox type="warning" showIcon={false}>
                    {job.error}
                  </AlertBox>
                ) : null}
                {job.log_tail ? (
                  <Disclosure label={<> {'转换日志'} </>}>
                    <pre>{job.log_tail}</pre>
                  </Disclosure>
                ) : null}
              </article>
            ))}
            {total ? (
              <PagePagination
                page={page}
                total={total}
                pageSize={pageSize}
                busy={loading || busy}
                onChange={changePage}
                onSizeChange={(event) => {
                  bindings.pageSize.value = event
                  changePage(1)
                }}
              />
            ) : null}
          </Flex>
          <Flex justify="end" wrap gap="small" style={{ marginBlockStart: 16 }}>
            <ActionButton
              disabled={busy}
              onClick={() => {
                props.onClose?.()
              }}
            >
              {'关闭'}
            </ActionButton>
          </Flex>
        </AppDialog>
      </>
    )
  }
})
