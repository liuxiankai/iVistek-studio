export interface TrainingOptions {
  request_id: string
  dataset_id: string
  name: string
  base_model_id: string | null
  preset: string
  epochs: number
  image_size: number
  batch: number
  device: string
  seed: number
  workers?: number
  amp?: boolean
  image_cache?: 'auto' | 'off'
}
export interface TrainingEvidence {
  history?: { epoch: number; metrics: Record<string, number>; elapsed_seconds: number }[]
  best_epoch?: number | null
  runtime?: Record<string, string>
  final_evaluated?: boolean
}
export interface TrainingTask {
  evidence?: TrainingEvidence
  id: string
  project_id: string
  dataset_id: string
  base_model_id: string | null
  name: string
  state: string
  epoch: number
  error: string
  log_tail: string
  options: TrainingOptions
  metrics: Record<string, number>
  cancel_requested: boolean
  created_at: string
  updated_at: string
}
export interface ModelVersion {
  image_size?: number
  id: string
  project_id: string
  dataset_id: string
  name: string
  sha256: string
  size_bytes: number
  metrics: Record<string, number>
  created_at: string
}
export interface ModelExport {
  id: string
  model_id: string
  state: string
  options: { image_size: number; dynamic: boolean }
  cancel_requested: boolean
  error: string
  log_tail: string
  size_bytes: number
  created_at: string
}
export const exportStateLabels: Record<string, string> = {
  preparing: '准备模型',
  transferring: '传输模型',
  queued: '等待转换',
  running: '转换与校验中',
  collecting: '保存 ONNX',
  succeeded: '导出完成',
  failed: '导出失败',
  cancelling: '正在取消',
  cancelled: '已取消',
  interrupted: '已中断',
}
export interface TrainingEnvironment {
  reachable: boolean
  installed: boolean
  engine_version: string
  message: string
}
export const stateLabels: Record<string, string> = {
  preparing: '准备数据',
  transferring: '传输资源',
  queued: '等待训练',
  running: '训练中',
  cancelling: '正在取消',
  collecting: '保存模型',
  succeeded: '已完成',
  failed: '失败',
  cancelled: '已取消',
  interrupted: '已中断',
}
export const terminal = new Set(['succeeded', 'failed', 'cancelled', 'interrupted'])
export const metricLabels: Record<string, string> = {
  'metrics/precision(B)': '精确率',
  'metrics/recall(B)': '召回率',
  'metrics/mAP50(B)': 'mAP50',
  'metrics/mAP50-95(B)': 'mAP50–95',
}
