export type Role = 'platform' | 'trainer' | 'inference' | 'station'
export type State = 'online' | 'offline' | 'unauthorized' | 'incompatible'
export interface Service {
  role: Role
  service_id: string
  state: State
  capabilities: string[]
}
export interface System {
  services: Service[]
}
export const roles: Role[] = ['platform', 'trainer', 'inference', 'station']

function isService(value: unknown): value is Service {
  if (typeof value !== 'object' || value === null) return false
  const row = value as Record<string, unknown>
  return (
    typeof row.role === 'string' &&
    roles.includes(row.role as Role) &&
    typeof row.service_id === 'string' &&
    row.service_id.length > 0 &&
    ['online', 'offline', 'unauthorized', 'incompatible'].includes(String(row.state)) &&
    Array.isArray(row.capabilities) &&
    row.capabilities.every((item) => typeof item === 'string')
  )
}

function isSystem(value: unknown): value is System {
  if (typeof value !== 'object' || value === null) return false
  const row = value as Record<string, unknown>
  if (!Array.isArray(row.services) || !row.services.every(isService)) return false
  const services = row.services
  const expected: Role[] = ['platform', 'trainer', 'inference']
  return (
    new Set(services.map((service) => service.role)).size === services.length &&
    new Set(services.map((service) => service.service_id)).size === services.length &&
    expected.every((role) => services.some((service) => service.role === role))
  )
}

export async function getSystem(signal: AbortSignal): Promise<System> {
  const response = await fetch('/api/system', { signal })
  if (!response.ok) throw new Error('暂时无法读取状态，请确认服务端已经启动。')
  const body: unknown = await response.json()
  if (!isSystem(body)) throw new Error('服务返回的状态格式不匹配，请检查版本。')
  return body
}
