import { Alert, Button, Col, Flex, Input, InputNumber, Row, Typography, Upload } from 'antd'
import { Film, UploadCloud, X } from 'lucide-react'
import { useNotices } from '../../components/Notices'
import { message, request } from '../../lib/http'
import { uploadFile } from '../../lib/upload'
import { derive, onDispose, state, view } from '../../lib/viewModel'
import { type ImportBatch, projectPath } from './api'
import { byteLabel } from './importProgress'
import ImportProgress from './ImportProgressView'

type UploadItem = { file: File; id: string; name: string }

type Props = { projectId: string } & {
  onChanged?: (...args: []) => void
  onBusy?: (...args: [value: boolean]) => void
  onActiveBatch?: (...args: [id: string]) => void
}
export default view<Props>((props) => {
  const notices = useNotices()
  const file = state<File | null>(null)
  const name = state(''),
    source = state(''),
    error = state('')
  const interval = state<number | null>(1),
    start = state<number | null>(0),
    end = state<number | null>(null)
  const duration = state<number | null>(null),
    percentage = state(0),
    busy = state(false)
  const phase = state<'preparing' | 'uploading' | 'submitting'>('preparing')
  const transferred = state(0)
  let controller: AbortController | undefined
  let disposed = false
  const effectiveEnd = derive(() =>
    end.value === null
      ? duration.value
      : duration.value === null
        ? end.value
        : Math.min(end.value, duration.value),
  )
  const estimate = derive(() =>
    effectiveEnd.value !== null && start.value !== null && interval.value
      ? Math.max(0, Math.ceil((effectiveEnd.value - start.value) / interval.value))
      : null,
  )
  const validation = derive(() => {
    if (interval.value === null || interval.value < 0.1 || interval.value > 3600)
      return '抽帧间隔需在 0.1～3600 秒之间。'
    if (start.value === null || start.value < 0 || start.value >= 7200)
      return '开始时间需在 0～7200 秒之间。'
    if (effectiveEnd.value !== null && effectiveEnd.value <= start.value)
      return '结束时间必须晚于开始时间，且开始时间不能超出视频时长。'
    if ((end.value ?? effectiveEnd.value ?? 0) > 7200)
      return '请设置结束时间，最多处理视频前 2 小时。'
    if (estimate.value !== null && estimate.value > 5000)
      return '预计超过 5000 张，请增大间隔或缩短时间范围。'
    return ''
  })
  function choose(values: UploadItem[]) {
    if (busy.value) return
    const chosen = values.at(-1)?.file
    if (!chosen) return
    if (chosen.size > 2 * 1024 ** 3) {
      error.value = '单个视频不能超过 2 GB。'
      return
    }
    if (source.value) URL.revokeObjectURL(source.value)
    file.value = chosen
    source.value = URL.createObjectURL(chosen)
    duration.value = null
    error.value = ''
    name.value = `${chosen.name.replace(/\.[^.]+$/, '')} 抽帧`.slice(0, 100)
  }
  function metadata(event: Event | React.SyntheticEvent) {
    const value = (event.target as HTMLVideoElement).duration
    duration.value = Number.isFinite(value) && value > 0 ? value : null
  }
  async function submit() {
    if (!file.value || busy.value || validation.value || !name.value.trim()) return
    busy.value = true
    props.onBusy?.(true)
    percentage.value = 0
    transferred.value = 0
    phase.value = 'preparing'
    error.value = ''
    controller = new AbortController()
    const signal = controller.signal
    let batchId = ''
    const base = `${projectPath(props.projectId)}/imports`
    try {
      const batch = await request<ImportBatch>(base, {
        method: 'POST',
        body: JSON.stringify({
          name: name.value.trim(),
          video: {
            interval_seconds: interval.value,
            start_seconds: start.value,
            end_seconds: end.value,
          },
        }),
      })
      batchId = batch.id
      props.onActiveBatch?.(batchId)
      if (disposed || signal.aborted) throw new DOMException('上传已停止', 'AbortError')
      phase.value = 'uploading'
      await uploadFile(
        `${base}/${batchId}/video?filename=${encodeURIComponent(file.value.name)}`,
        file.value,
        signal,
        (value, loaded) => {
          percentage.value = value
          transferred.value = Math.min(loaded, file.value?.size ?? loaded)
        },
      )
      if (disposed || signal.aborted) throw new DOMException('上传已停止', 'AbortError')
      phase.value = 'submitting'
      await request(`${base}/${batchId}/submit`, { method: 'POST' })
      if (signal.aborted) throw new DOMException('上传已停止', 'AbortError')
      if (!disposed) {
        notices.success('视频已上传，正在后台抽帧')
        file.value = null
        URL.revokeObjectURL(source.value)
        source.value = ''
        duration.value = null
      }
    } catch (cause) {
      if (signal.aborted || disposed) {
        if (batchId && !disposed) {
          try {
            await request(`${base}/${batchId}/cancel`, { method: 'POST' })
          } catch (cancelError) {
            error.value = `${message(cancelError)} 请在导入记录中取消批次。`
          }
        }
      } else
        error.value = `${message(cause)}${batchId ? ' 已接收的视频可在导入记录中继续处理；未完成上传请取消批次后重试。' : ''}`
    } finally {
      if (!disposed) {
        busy.value = false
        props.onBusy?.(false)
        props.onActiveBatch?.('')
        props.onChanged?.()
      }
    }
  }
  onDispose(() => {
    disposed = true
    controller?.abort()
    if (source.value) URL.revokeObjectURL(source.value)
  })
  const bindings = {
    file,
    error,
    busy,
    percentage,
    phase,
    transferred,
    name,
    duration,
    source,
    interval,
    start,
    end,
    estimate,
    validation,
  }
  return () => {
    const file = bindings.file.value
    const error = bindings.error.value
    const busy = bindings.busy.value
    const percentage = bindings.percentage.value
    const phase = bindings.phase.value

    const transferred = bindings.transferred.value
    const name = bindings.name.value
    const duration = bindings.duration.value
    const source = bindings.source.value
    const interval = bindings.interval.value
    const start = bindings.start.value
    const end = bindings.end.value
    const estimate = bindings.estimate.value
    const validation = bindings.validation.value

    return (
      <Flex vertical gap="middle">
        {error ? <Alert type="error" showIcon role="alert" message={error} /> : null}
        {busy ? (
          <ImportProgress
            steps={['上传视频', '视频抽帧', '图片入库']}
            step={0}
            title={
              phase === 'preparing'
                ? '正在创建导入任务'
                : phase === 'submitting'
                  ? '上传完成，正在提交任务'
                  : percentage === 100
                    ? '文件已发送，等待服务端确认'
                    : '正在上传视频'
            }
            percentage={phase === 'uploading' ? percentage : null}
            detail={`${byteLabel(transferred)} / ${byteLabel(file?.size ?? 0)} · 上传期间请保持当前页面打开`}
          />
        ) : null}
        <Upload.Dragger
          aria-label="选择导入视频"
          accept=".mp4,.mov,.mkv,.webm,.avi"
          disabled={busy}
          showUploadList={false}
          fileList={[]}
          beforeUpload={(item, batch) => {
            if (item === batch[0]) {
              choose(batch.map((entry) => ({ file: entry, id: entry.uid, name: entry.name })))
            }
            return Upload.LIST_IGNORE
          }}
        >
          <Flex vertical align="center" gap="small" aria-label="选择或拖放视频">
            <Film size={28} strokeWidth={1.5} />
            <strong>{file ? file.name : '拖放视频到这里，或点击选择'}</strong>
            <Typography.Text type="secondary">
              {file
                ? `${byteLabel(file.size)} · 点击更换视频`
                : 'MP4 / MOV / MKV / WebM / AVI · 每批一个视频 · 最大 2 GB'}
            </Typography.Text>
          </Flex>
        </Upload.Dragger>
        {file ? (
          <Row gutter={[16, 16]} align="top">
            <Col xs={24} style={{ minWidth: 0 }}>
              <Flex vertical gap="small">
                <Flex align="center" gap={6}>
                  <Film size={15} />
                  <Typography.Text strong>视频预览</Typography.Text>
                  {duration !== null ? (
                    <Typography.Text type="secondary">{duration.toFixed(1)} 秒</Typography.Text>
                  ) : null}
                </Flex>
                <video
                  key={source}
                  src={source}
                  controls
                  preload="metadata"
                  onLoadedMetadata={metadata}
                  style={{
                    width: '100%',
                    borderRadius: 8,
                    background: 'var(--ant-color-fill-quaternary)',
                  }}
                />
                <Typography.Text type="secondary">
                  预览用于确认素材；如浏览器无法播放，仍可提交给后台解码。
                </Typography.Text>
              </Flex>
            </Col>
            <Col xs={24} style={{ minWidth: 0 }}>
              <form
                onSubmit={(event) => {
                  event.preventDefault()
                  submit()
                }}
              >
                <Flex vertical gap="middle">
                  <Flex vertical gap={2}>
                    <Typography.Text strong>抽帧设置</Typography.Text>
                    <Typography.Text type="secondary">按固定时间间隔提取图片</Typography.Text>
                  </Flex>
                  <Flex vertical gap={4}>
                    <label htmlFor="video-batch-name">批次名称</label>
                    <Input
                      id="video-batch-name"
                      value={name}
                      maxLength={100}
                      disabled={busy}
                      onChange={(event) => {
                        bindings.name.value = event.target.value
                      }}
                    />
                  </Flex>
                  <Row gutter={[8, 8]}>
                    <Col xs={24} sm={8}>
                      <Flex vertical gap={4}>
                        <label htmlFor="frame-interval">抽帧间隔（秒）</label>
                        <InputNumber
                          id="frame-interval"
                          value={interval}
                          min={0.1}
                          max={3600}
                          step={0.1}
                          disabled={busy}
                          style={{ width: '100%' }}
                          onChange={(value) => {
                            bindings.interval.value = value
                          }}
                        />
                      </Flex>
                    </Col>
                    <Col xs={24} sm={8}>
                      <Flex vertical gap={4}>
                        <label htmlFor="video-start">开始时间（秒）</label>
                        <InputNumber
                          id="video-start"
                          value={start}
                          min={0}
                          max={7199.9}
                          disabled={busy}
                          style={{ width: '100%' }}
                          onChange={(value) => {
                            bindings.start.value = value
                          }}
                        />
                      </Flex>
                    </Col>
                    <Col xs={24} sm={8}>
                      <Flex vertical gap={4}>
                        <label htmlFor="video-end">结束时间（秒）</label>
                        <InputNumber
                          id="video-end"
                          value={end}
                          min={0.1}
                          max={7200}
                          placeholder="视频结尾"
                          disabled={busy}
                          style={{ width: '100%' }}
                          onChange={(value) => {
                            bindings.end.value = value
                          }}
                        />
                      </Flex>
                    </Col>
                  </Row>
                  <Flex vertical gap={2}>
                    <Typography.Text strong>
                      {estimate !== null
                        ? `预计最多 ${estimate.toLocaleString()} 张`
                        : '上传后确认抽帧数量'}
                    </Typography.Text>
                    <Typography.Text type="secondary">
                      每隔 {interval ?? '—'} 秒一张 · 结束时间不包含在内
                    </Typography.Text>
                  </Flex>
                  {validation ? (
                    <Alert type="warning" showIcon role="alert" message={validation} />
                  ) : null}
                  <Flex align="center" wrap gap="small">
                    {!busy ? (
                      <Button
                        type="primary"
                        htmlType="submit"
                        icon={<UploadCloud size={16} />}
                        disabled={!!validation || !name.trim()}
                      >
                        上传并抽帧
                      </Button>
                    ) : (
                      <Button
                        icon={<X size={16} />}
                        onClick={() => {
                          controller?.abort()
                        }}
                      >
                        停止上传
                      </Button>
                    )}
                    <Typography.Text type="secondary">
                      每批最多 5000 张，相同内容自动跳过
                    </Typography.Text>
                  </Flex>
                </Flex>
              </form>
            </Col>
          </Row>
        ) : null}
      </Flex>
    )
  }
})
