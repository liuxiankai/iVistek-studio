/** SDK image inspection presentation contract, shared by scene UI and canvas overlays. */
export interface ImageOverlay {
  label: string
  role: 'reference' | 'target' | 'issue'
  points: { x: number; y: number }[]
}
export interface ImageCheck {
  name: string
  status: 'pass' | 'fail' | 'unknown'
  message: string
}
export function object(value: unknown): value is Record<string, unknown> {
  return !!value && typeof value === 'object' && !Array.isArray(value)
}
export function overlays(value: unknown): ImageOverlay[] {
  if (!Array.isArray(value) || value.length > 32) return []
  return value.every(
    (item: unknown) =>
      object(item) &&
      typeof item.label === 'string' &&
      ['reference', 'target', 'issue'].includes(String(item.role)) &&
      Array.isArray(item.points) &&
      item.points.length >= 3 &&
      item.points.length <= 64 &&
      item.points.every(
        (p: unknown) =>
          object(p) &&
          [p.x, p.y].every((n) => typeof n === 'number' && Number.isFinite(n) && n >= 0 && n <= 1),
      ),
  )
    ? (value as ImageOverlay[])
    : []
}
export function checks(value: unknown): ImageCheck[] | null {
  if (!Array.isArray(value) || value.length > 32) return null
  return value.every(
    (c: unknown) =>
      object(c) &&
      typeof c.name === 'string' &&
      typeof c.message === 'string' &&
      ['pass', 'fail', 'unknown'].includes(String(c.status)),
  )
    ? (value as ImageCheck[])
    : null
}
