import { Alert, Button, Descriptions, Flex, Spin, Typography, Upload } from 'antd'
import { Camera, FileImage, ImagePlus, Scan } from 'lucide-react'
import AppDialog from '../../components/AppDialog'
import { message, request } from '../../lib/http'
import { derive, onDispose, state, view } from '../../lib/viewModel'
import './referenceCalibration.css'
import { cameraSample } from './cameraSample'
import RegionOverlay from './RegionOverlay'
import type { Device, Rect, ReferenceSample, Regions } from './types'

type Props = {
  base: string
  sample: ReferenceSample | null
  device?: Device
  camera: string
} & {
  onConfirm: (sample: ReferenceSample) => void
  onClose: () => void
}
export default view<Props>((props) => {
  const draft = state<ReferenceSample | null>(props.sample)
  const preview = state(''),
    filename = state(''),
    error = state(''),
    busy = state(false),
    aspect = state(1)
  let content: Blob | undefined,
    alive = true
  const areas = derive((): Regions => (draft.value ? { 基准区域: draft.value.region } : {}))
  async function select(provide: () => Promise<Blob>, name: string) {
    if (busy.value) return
    busy.value = true
    error.value = ''
    let original = ''
    try {
      const file = await provide()
      original = URL.createObjectURL(file)
      const image = new Image()
      image.src = original
      await image.decode()
      if (image.naturalWidth * image.naturalHeight > 24_000_000)
        throw Error('请选择不超过 2400 万像素的图片')
      const scale = Math.min(1, 1920 / Math.max(image.naturalWidth, image.naturalHeight))
      const canvas = document.createElement('canvas')
      canvas.width = Math.max(1, Math.round(image.naturalWidth * scale))
      canvas.height = Math.max(1, Math.round(image.naturalHeight * scale))
      const ctx = canvas.getContext('2d')
      if (!ctx) throw Error('无法读取图片')
      ctx.drawImage(image, 0, 0, canvas.width, canvas.height)
      const blob = await new Promise<Blob | null>((resolve) =>
        canvas.toBlob(resolve, 'image/jpeg', 0.92),
      )
      if (!blob || blob.size > 1900 * 1024) throw Error('图片过大，请缩小尺寸后重试')
      if (!alive) return
      if (preview.value) URL.revokeObjectURL(preview.value)
      content = blob
      preview.value = URL.createObjectURL(blob)
      filename.value = name
      aspect.value = canvas.width / canvas.height
      draft.value = null
    } catch (e) {
      if (alive)
        error.value = e instanceof DOMException ? '无法读取这张图片，请重新选择' : message(e)
    } finally {
      if (original) URL.revokeObjectURL(original)
      if (alive) busy.value = false
    }
  }
  async function calibrate(region: Rect) {
    if (!content || busy.value) return
    busy.value = true
    error.value = ''
    try {
      const query = new URLSearchParams(
        Object.fromEntries(Object.entries(region).map(([k, v]) => [k, String(v)])),
      )
      const sample = await request<ReferenceSample>(props.base + '/reference-sample?' + query, {
        method: 'POST',
        body: content,
      })
      if (alive) draft.value = sample
    } catch (e) {
      if (alive) error.value = message(e)
    } finally {
      if (alive) busy.value = false
    }
  }
  onDispose(() => {
    alive = false
    if (preview.value) URL.revokeObjectURL(preview.value)
  })
  return () => {
    const sample = draft.value
    const original = preview.value
    const hasImage = !!original || !!sample
    const loading = busy.value
    const uploadProps = {
      'aria-label': '选择合格样图',
      accept: 'image/*',
      disabled: loading,
      showUploadList: false,
      beforeUpload: (file: File) => {
        void select(async () => file, file.name)
        return Upload.LIST_IGNORE
      },
    }
    const cropWidth = sample && Math.max(1, Math.round(sample.region.width * sample.frame_width))
    const cropHeight = sample && Math.max(1, Math.round(sample.region.height * sample.frame_height))
    const crop =
      sample && cropWidth && cropHeight ? (
        <img
          className="calibration-crop"
          alt="已保存的基准区域"
          src={'data:image/png;base64,' + sample.thumbnail}
          style={{
            width: 'min(100%, ' + (144 * cropWidth) / cropHeight + 'px)',
            aspectRatio: cropWidth / cropHeight,
          }}
        />
      ) : null
    return (
      <AppDialog
        title="基准标定"
        className="calibration-dialog"
        width={original ? 'min(94vw, calc(104dvh + 280px), 1480px)' : 'min(94vw, 580px)'}
        busy={loading}
        onClose={props.onClose}
      >
        <Flex vertical gap={16}>
          <Flex align="center" justify="space-between" gap={12} wrap>
            <Typography.Text
              type="secondary"
              ellipsis={{ tooltip: filename.value }}
              className="calibration-caption"
            >
              {original
                ? filename.value
                : sample
                  ? '当前模板使用的基准区域'
                  : '选择一张同机位、标签贴放正确的工件照片。'}
            </Typography.Text>
            <Flex gap={8} wrap>
              {hasImage && (
                <Upload {...uploadProps}>
                  <Button disabled={loading} icon={<FileImage size={15} />}>
                    更换样图
                  </Button>
                </Upload>
              )}
              {props.device && (
                <Button
                  disabled={loading || !props.device.online || !props.camera}
                  icon={<Camera size={15} />}
                  onClick={() => {
                    const device = props.device
                    if (device)
                      void select(
                        () => cameraSample(props.base, device.id, props.camera),
                        '相机实拍图',
                      )
                  }}
                >
                  取实拍图
                </Button>
              )}
            </Flex>
          </Flex>
          {!hasImage ? (
            <Upload.Dragger {...uploadProps} className="calibration-upload">
              <Flex vertical align="center" gap={12}>
                <span className="calibration-upload-icon">
                  <ImagePlus size={28} />
                </span>
                <Typography.Text strong>选择或拖入合格样图</Typography.Text>
              </Flex>
            </Upload.Dragger>
          ) : (
            <div className={original ? 'calibration-workspace' : 'calibration-saved'}>
              {original && (
                <div className="calibration-stage">
                  <div
                    style={{
                      position: 'relative',
                      width: 'min(100%, ' + aspect.value * 56 + 'dvh)',
                      aspectRatio: aspect.value,
                    }}
                  >
                    <img src={original} alt={filename.value} />
                    <RegionOverlay
                      label="在合格样图上框选基准区域"
                      drawable={!loading}
                      regions={areas.value}
                      onDraw={calibrate}
                    />
                  </div>
                </div>
              )}
              <section className="calibration-region" aria-label="选区预览">
                <Typography.Text strong>选区预览</Typography.Text>
                <div className="calibration-thumbnail">
                  {loading ? (
                    <Spin />
                  ) : (
                    crop || (
                      <Flex vertical align="center" gap={8}>
                        <Scan size={24} />
                        <span>等待框选</span>
                      </Flex>
                    )
                  )}
                </div>
                {sample ? (
                  <Descriptions
                    size="small"
                    column={1}
                    colon={false}
                    items={[
                      {
                        key: 'frame',
                        label: '标定画幅',
                        children: sample.frame_width + ' × ' + sample.frame_height + ' px',
                      },
                      {
                        key: 'crop',
                        label: '选区尺寸',
                        children: cropWidth + ' × ' + cropHeight + ' px',
                      },
                    ]}
                  />
                ) : null}
                {original && (
                  <Typography.Text type="secondary">
                    {sample ? '拖动可重新框选。' : '在样图上拖动，框住标签边缘和清晰图案。'}
                  </Typography.Text>
                )}
              </section>
            </div>
          )}
          {error.value && <Alert type="error" showIcon title={error.value} />}
          <Flex className="calibration-actions" justify="end" gap={8}>
            <Button disabled={loading} onClick={props.onClose}>
              取消
            </Button>
            <Button
              type="primary"
              loading={loading}
              disabled={!sample || loading || !!error.value}
              onClick={() => {
                if (sample) props.onConfirm(sample)
              }}
            >
              完成标定
            </Button>
          </Flex>
        </Flex>
      </AppDialog>
    )
  }
})
