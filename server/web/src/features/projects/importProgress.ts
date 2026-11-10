import type { ImportBatch } from './api'

export const activeImport = (batch: ImportBatch) =>
  ['uploading', 'queued', 'running'].includes(batch.state)

export function byteLabel(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 ** 2) return `${(bytes / 1024).toFixed(1)} KB`
  if (bytes < 1024 ** 3) return `${(bytes / 1024 ** 2).toFixed(1)} MB`
  return `${(bytes / 1024 ** 3).toFixed(2)} GB`
}

export function batchProgress(batch: ImportBatch) {
  const steps = batch.video ? ['上传视频', '视频抽帧', '图片入库'] : ['上传图片', '图片入库']
  if (batch.state === 'uploading')
    return {
      steps,
      step: 0,
      title: '等待完成上传',
      percentage: null,
      detail: '上传进度仅在发起上传的页面显示；已接收的文件可继续处理。',
    }
  if (batch.state === 'queued')
    return {
      steps,
      step: 1,
      title: '已上传，等待后台处理',
      percentage: null,
      detail: '任务已提交，可以离开页面，后台会自动继续。',
    }
  if (batch.video?.status === 'pending') {
    const video = batch.video
    const end =
      video.end_seconds === null
        ? video.duration_seconds
        : video.duration_seconds === null
          ? video.end_seconds
          : Math.min(video.end_seconds, video.duration_seconds)
    // The decoder reads from the beginning, including frames before the requested start.
    const percentage =
      end && end > 0
        ? Math.min(99, Math.max(0, Math.floor((video.position_seconds / end) * 100)))
        : null
    return {
      steps,
      step: 1,
      title: '正在读取视频并抽帧',
      percentage,
      detail: `已读取 ${video.position_seconds.toFixed(1)}${end ? ` / ${end.toFixed(1)}` : ''} 秒 · 已抽取 ${video.extracted} 张${end ? '' : ' · 总时长暂未确定'}`,
    }
  }
  const processed = batch.succeeded + batch.duplicate + batch.failed
  return {
    steps,
    step: steps.length - 1,
    title: '正在校验并入库',
    percentage: batch.total ? Math.min(100, Math.floor((processed / batch.total) * 100)) : null,
    detail: `已处理 ${processed} / ${batch.total} 张 · 校验图片、去重并生成缩略图`,
  }
}
