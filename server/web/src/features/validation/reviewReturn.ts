import { afterPaint as nextTick } from '../../lib/viewModel'
import { beforeLeave as onBeforeRouteLeave, activeRoute as useRoute } from '../../lib/navigation'

interface ListPosition {
  page: number
  pageSize: number
  index: number
}
interface QueuePosition extends ListPosition {
  view: 'reviews'
  status: string
}
interface ReportPosition extends ListPosition {
  view: 'results'
  kind: string
  category: string | null
  imagePage: number
  imagePageSize: number
}
type Position = QueuePosition | ReportPosition
type ReturnPoint = Position & { image: string; run: string; top: number; origin: string }

export function useReviewReturn(capture: (image: string, run: string) => Position | undefined) {
  const route = useRoute()
  const point: ReturnPoint | undefined = window.history.state?.reviewReturn
  const saved = point?.origin === route.fullPath ? point : undefined
  onBeforeRouteLeave((to, from) => {
    const { image, review } = to.query
    if (
      to.path !== `/projects/${from.params.projectId}/annotate` ||
      typeof image !== 'string' ||
      typeof review !== 'string'
    )
      return
    const position = capture(image, review)
    if (!position) return
    const row = document.querySelectorAll<HTMLElement>('[data-review-row]')[position.index]
    const top = Math.max(
      80,
      Math.min(innerHeight - 100, row?.getBoundingClientRect().top ?? innerHeight / 2),
    )
    window.history.replaceState(
      {
        ...window.history.state,
        reviewReturn: { ...position, image, run: review, top, origin: from.fullPath },
      },
      '',
    )
  })
  return saved
}
export async function restoreReviewRow(saved: ReturnPoint) {
  if (window.history.state?.reviewReturn?.origin === saved.origin) {
    const state = { ...window.history.state }
    delete state.reviewReturn
    window.history.replaceState(state, '')
  }
  await nextTick()
  const rows = Array.from(document.querySelectorAll<HTMLElement>('[data-review-row]'))
  const row =
    rows.find((el) => el.dataset.reviewRow === saved.run + '/' + saved.image) ??
    rows[Math.min(Math.max(saved.index, 0), rows.length - 1)]
  if (!row) return
  const control = row.matches('button,a')
    ? row
    : (row.querySelector<HTMLElement>('[data-open-review]') ??
      row.querySelector<HTMLElement>('a,button'))
  control?.focus({ preventScroll: true })
  window.scrollBy(0, row.getBoundingClientRect().top - saved.top)
}
