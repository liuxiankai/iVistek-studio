export interface Conversation {
  id: string
  title: string
}
export interface Turn {
  id: string
  input: { message: string; selected_images: string[]; context_project_id?: string | null }
  state: string
  answer: string
  error: string
  trace: { title: string; state: string; error?: string }[]
  usage: { prompt_tokens?: number; completion_tokens?: number }
}
export interface Action {
  id: string
  turn_id: string
  project_id: string | null
  tool: string
  state: string
  error: string
  preview: {
    title: string
    project: string
    dataset?: string
    model?: string
    notice?: string
    parameters: Record<string, unknown>
    images?: { id: string; filename: string }[]
    categories?: { id: string; name: string; description: string }[]
    report?: {
      total: number
      excluded: number
      splits: Record<string, number>
      warnings: string[]
      categories: { name: string; train: number; val: number; test: number }[]
    }
  }
  result: { id?: string; tab?: string }
  progress?: { state?: string; epoch?: number; total?: number; completed?: number; error?: string }
}
export interface ConversationDetail {
  id: string
  turns: Turn[]
  actions: Action[]
}
export const states: Record<string, string> = {
  queued: '排队中',
  running: '处理中',
  succeeded: '已完成',
  failed: '失败',
  cancelled: '已停止',
  interrupted: '已中断',
  pending: '等待确认',
  submitted: '已提交',
  executing: '提交中',
  rejected: '已拒绝',
  superseded: '已被新消息替代',
  preparing: '准备数据',
  partial: '部分完成',
}
