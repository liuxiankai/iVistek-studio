import type { DetectionCategory, DetectionResult, Judgment } from '../detection/api'

export interface FieldCommand {
  version: 1
  type: 'start' | 'status' | 'subscribe' | 'stop'
  request_id: string
  code?: string
  product_id?: string
  inspection_item?: string
  attributes?: Record<string, string>
  include_image?: boolean
}
export interface DiagnosticJob {
  id: string
  state: 'pending' | 'succeeded' | 'failed'
  transport: 'controller' | 'twin'
  command: FieldCommand
  reply: FieldReply
  error: string
  elapsed_ms: number
  created_at: number
  expires_at: number
}
export interface DiagnosticSnapshot {
  live?: LiveDiagnostic
  communication: {
    state: string
    error: string
    revision: number
    applied_revision: number
    config_error: string
  }
  online: boolean
  diagnostic_protocol: number
  last_seen: number
  metrics: {
    controller_clients: number
    twin_clients: number
    last_command: string
    last_request_id: string | null
    last_command_at: number
    last_elapsed_ms: number
    last_reply_code: number
    last_delivery_at: number
  } | null
  jobs: DiagnosticJob[]
  applications: {
    id: string
    name: string
    external_code: string
    revision: number
    plans?: DiagnosticPlan[]
  }[]
  captures: { session_id: string; source_id: string; state: string; error: string }[]
  detection: {
    judgment?: Judgment
    id: string
    state: string
    error: string
    processed: number
    source_id: string
    plugin_name: string
    model_name: string
    plan_name?: string
    inspection_item?: string
    categories: DetectionCategory[]
    product_id: string
    request_id: string
    result: DetectionResult | null
    final_scene?: DetectionResult['scene'] | null
  } | null
}

export interface FieldReply {
  type?: 'snapshot' | 'error'
  state?: string
  valid?: boolean
  message?: string
  request_id?: string
  product_id?: string
  session_id?: string
  end_reason?: string
  replaces_session_id?: string
  replaced_by_session_id?: string
  result?: DetectionResult | null
  judgment?: Judgment
  image_requested?: boolean
  image_valid?: boolean
  image_receipt?: { received: boolean; bytes: number; sequence: number }
  categories?: DetectionCategory[]
  station_id?: string
  plan_name?: string
  inspection_item?: string
  terminal?: boolean
  code?: number
}

export interface LiveDiagnosticEvent {
  sequence: number
  at: number
  direction: 'sent' | 'received' | 'system'
  kind: string
  request_id: string
  payload: string
  truncated: boolean
}
export interface LiveDiagnostic {
  connection_id?: string
  transport?: 'controller' | 'twin'
  state: 'connecting' | 'connected' | 'disconnected' | 'error'
  error?: string
  fresh?: boolean
  reported_at?: number
  sent?: number
  received?: number
  last_received_at?: number
  request_id?: string
  reply?: FieldReply
  events?: LiveDiagnosticEvent[]
}
export interface DiagnosticPlan {
  id: string
  name: string
  inspection_item: string
  match: Record<string, string>
  model_name: string
  source_name: string
}
