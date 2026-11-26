export interface VideoSource {
  id: string
  name: string
  kind: 'file' | 'rtsp' | 'image'
  address: string
  username: string
  has_password: boolean
  enabled: boolean
  loop: boolean
  preview_fps: number
  preview_width: number
}
export interface SourceStatus {
  source_id: string
  state: string
  error: string
  width: number
  height: number
}
export interface Station {
  id: string
  name: string
  hostname: string
  os: string
  agent_version: string
  enabled: boolean
  online: boolean
  last_seen: number
  revision: number
  applied_revision: number
  config_state: 'offline' | 'applied' | 'pending' | 'error'
  config_error: string
  sources: VideoSource[]
  statuses: SourceStatus[]
}
export interface ConfigurationVersion {
  revision: number
  created_at: string
  name: string
  enabled: boolean
  sources: VideoSource[]
}
export const configLabels = {
  offline: '等待工位上线',
  applied: '配置已应用',
  pending: '配置待应用',
  error: '配置异常',
}
export const stateLabels: Record<string, string> = {
  idle: '待预览',
  connecting: '正在连接',
  live: '正在采集',
  retrying: '重连中',
  ended: '播放结束',
  error: '采集异常',
  disabled: '已停用',
}
