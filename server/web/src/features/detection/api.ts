export interface Plugin {
  id: string
  version: string
  name: string
  description: string
  tasks: string[]
  api_version: number
  config_version: number
  result_version: number
  capabilities: { inputs: string[]; stateful: boolean; can_complete: boolean }
}
export interface DetectionCategory {
  id: string
  name: string
  description: string
  color: string
  class_index: number
}
export interface PlanInput {
  id: string
  name: string
  project_id: string
  source_id: string
  inspection_item: string
  match: Record<string, string>
  model_id: string
  plugin_id: string
  plugin_config: Record<string, unknown>
  confidence: number
  image_size: number
  device: string
}
export interface PlanConfig extends PlanInput {
  project_name: string
  source_name: string
  model_name: string
  model_sha256: string
  plugin_name: string
  plugin_version: string
  plugin_contract?: Plugin
  task: string
  categories: DetectionCategory[]
}
export interface ApplicationInput {
  name: string
  external_code?: string
  station_id: string
  plans: PlanInput[]
  capture_fps: number
  capture_width: number
  duration_seconds: number
}
export interface ApplicationConfig extends ApplicationInput {
  plans: PlanConfig[]
  station_name: string
}
export interface SessionContext
  extends Omit<ApplicationConfig, 'plans'>, Omit<PlanConfig, 'id' | 'name'> {
  plan_id?: string
  plan_name?: string
  product_id?: string
  selection?: {
    plan_id: string
    inspection_item: string
    attributes: Record<string, string>
    product_id: string
  }
  external_trigger?: {
    origin?: 'diagnostic'
    request_id: string
    code: string
    product_id: string
    field_revision: number
    inspection_item?: string
    attributes?: Record<string, string>
  }
}
export interface Application {
  id: string
  name: string
  revision: number
  config: ApplicationConfig
  created_at: string
  updated_at: string
}
export interface Judgment {
  version: 1
  scope: 'none' | 'current' | 'final' | 'historical'
  outcome: 'unknown' | 'observed' | 'incomplete' | 'pass' | 'fail'
}
export interface DetectionResult {
  overlays?: import('./plugins/image-inspection').ImageOverlay[]
  result_basis?: 'session_end'
  finalized_at?: string
  judgment?: Judgment
  plan_id?: string
  inspection_item?: string
  plugin_result_version?: number
  session_id: string
  station_id: string
  source_id: string
  app_revision: number
  station_revision: number
  sequence: number
  width: number
  height: number
  elapsed_ms: number
  model_ms?: number
  decode_ms?: number
  evaluated_at: string
  detections: {
    category_id: string
    confidence: number
    x: number
    y: number
    width: number
    height: number
  }[]
  scene: {
    outcome: string
    terminal?: boolean
    message: string
    counts: Record<string, number>
    details?: Record<string, unknown>
  }
  jpeg_base64?: string
  image_remaining_ms?: number // Present on live replies; historical results have no live lifetime.
}
export interface Session {
  ended_at?: string
  request_id?: string
  judgment?: Judgment
  end_reason?: string
  replaces_session_id?: string
  replaced_by_session_id?: string
  id: string
  app_id: string
  app_revision: number
  station_id: string
  source_id: string
  station_revision: number
  state: string
  error: string
  processed: number
  expires_at: number
  created_at: string
  updated_at: string
  context: SessionContext
  last_result: Partial<DetectionResult>
}
export const activeStates = new Set(['loading', 'waiting', 'running'])
export const stateLabels: Record<string, string> = {
  loading: '准备检测',
  waiting: '等待画面',
  running: '检测中',
  stopped: '已停止',
  failed: '异常停止',
  completed: '判定完成',
}
export function sessionLabel(session: Pick<Session, 'state' | 'end_reason'>): string {
  return session.end_reason === 'replaced'
    ? '已被新检测接替'
    : (stateLabels[session.state] ?? session.state)
}
