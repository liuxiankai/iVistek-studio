import {
  afterMount as onMounted,
  onDispose as onUnmounted,
  state as ref,
  observe as watch,
  type Cell as Ref,
} from '../../lib/viewModel'

/** Page-local image selection. Only dragging changes selection; a click still previews. */
export function useImageMarquee(
  grid: Ref<HTMLElement | undefined>,
  selected: Ref<string[]>,
  enabled: () => boolean,
) {
  const rectangle = ref<{ left: number; top: number; width: number; height: number }>()
  let gesture:
    | {
        pointer: number
        originX: number
        originY: number
        clientX: number
        clientY: number
        initialX: number
        initialY: number
        before: string[]
        mode: 'replace' | 'add' | 'toggle'
        active: boolean
      }
    | undefined
  let frame = 0
  let suppressClick = false
  let completed: { before: string[]; after: string[] } | undefined

  function update() {
    const element = grid.value
    if (!gesture?.active || !element) return
    const bounds = element.getBoundingClientRect()
    const x = Math.max(0, Math.min(bounds.width, gesture.clientX - bounds.left))
    const y = Math.max(0, Math.min(bounds.height, gesture.clientY - bounds.top))
    const left = Math.min(gesture.originX, x),
      top = Math.min(gesture.originY, y)
    const width = Math.abs(x - gesture.originX),
      height = Math.abs(y - gesture.originY)
    rectangle.value = { left, top, width, height }
    const hits = new Set<string>()
    for (const card of element.querySelectorAll<HTMLElement>('[data-image-id]')) {
      const box = card.getBoundingClientRect()
      if (
        width > 0 &&
        height > 0 &&
        box.right > bounds.left + left &&
        box.left < bounds.left + left + width &&
        box.bottom > bounds.top + top &&
        box.top < bounds.top + top + height
      ) {
        hits.add(card.dataset.imageId!)
      }
    }
    const selection = new Set(gesture.mode === 'replace' ? [] : gesture.before)
    for (const id of hits) {
      if (gesture.mode === 'toggle' && selection.has(id)) selection.delete(id)
      else selection.add(id)
    }
    const next = [...selection]
    if (
      next.length !== selected.value.length ||
      next.some((id, index) => id !== selected.value[index])
    )
      selected.value = next
  }

  function tick() {
    if (!gesture?.active) return
    // This workspace scrolls with the document. Keep extending the rectangle at the viewport edge.
    const edge = 48
    const y = gesture.clientY
    const speed =
      y < edge
        ? -Math.min(18, (edge - y) / 3)
        : y > innerHeight - edge
          ? Math.min(18, (y - innerHeight + edge) / 3)
          : 0
    if (speed) window.scrollBy({ top: speed, behavior: 'instant' })
    update()
    frame = requestAnimationFrame(tick)
  }

  function start(event: PointerEvent | React.PointerEvent) {
    suppressClick = false
    if (
      !enabled() ||
      event.button !== 0 ||
      !event.isPrimary ||
      event.pointerType !== 'mouse' ||
      !grid.value
    )
      return
    const target = event.target as HTMLElement
    if (
      target.closest('[data-image-selection], a, input, [role="checkbox"]') ||
      (target.closest('button') && !target.closest('[data-image-preview]'))
    )
      return
    const bounds = grid.value.getBoundingClientRect()
    gesture = {
      pointer: event.pointerId,
      originX: event.clientX - bounds.left,
      originY: event.clientY - bounds.top,
      clientX: event.clientX,
      clientY: event.clientY,
      initialX: event.clientX,
      initialY: event.clientY,
      before: [...selected.value],
      mode: event.ctrlKey || event.metaKey ? 'toggle' : event.shiftKey ? 'add' : 'replace',
      active: false,
    }
  }

  function move(event: PointerEvent | React.PointerEvent) {
    if (!gesture || event.pointerId !== gesture.pointer) return
    if (!enabled() || !(event.buttons & 1)) {
      cancel()
      return
    }
    gesture.clientX = event.clientX
    gesture.clientY = event.clientY
    if (
      !gesture.active &&
      Math.hypot(event.clientX - gesture.initialX, event.clientY - gesture.initialY) >= 6
    ) {
      gesture.active = true
      suppressClick = true
      frame = requestAnimationFrame(tick)
    }
    if (gesture.active) {
      event.preventDefault()
      update()
    }
  }

  function finish(event: PointerEvent | React.PointerEvent) {
    if (!gesture || event.pointerId !== gesture.pointer) return
    gesture.clientX = event.clientX
    gesture.clientY = event.clientY
    update()
    if (gesture.active) completed = { before: gesture.before, after: selected.value }
    gesture = undefined
    rectangle.value = undefined
    cancelAnimationFrame(frame)
  }

  function cancel() {
    completed = undefined
    if (gesture?.active) selected.value = gesture.before
    gesture = undefined
    rectangle.value = undefined
    cancelAnimationFrame(frame)
  }

  function click(event: MouseEvent | React.MouseEvent) {
    if (!suppressClick) return
    suppressClick = false
    event.preventDefault()
    event.stopPropagation()
  }

  function key(event: KeyboardEvent) {
    if (
      event.key !== 'Escape' ||
      event.repeat ||
      event.isComposing ||
      event.defaultPrevented ||
      !enabled()
    )
      return
    if (
      event.target instanceof Element &&
      event.target.closest(
        'input, textarea, select, [contenteditable="true"], [role="dialog"], [role="combobox"]',
      )
    )
      return
    if (document.querySelector('[role="dialog"], [role="listbox"]')) return
    if (!gesture && !completed) return
    event.preventDefault()
    event.stopPropagation()
    if (gesture) cancel()
    else if (completed) {
      const before = completed.before
      completed = undefined
      selected.value = before
    }
  }
  function visibility() {
    if (document.hidden) cancel()
  }
  watch(
    selected,
    (value) => {
      // Checkbox edits, clear selection and page/filter changes invalidate the old snapshot.
      if (!gesture && value !== completed?.after) completed = undefined
    },
    { flush: 'sync' },
  )
  watch(
    enabled,
    (value) => {
      if (!value) cancel()
    },
    { flush: 'sync' },
  )
  onMounted(() => {
    window.addEventListener('pointermove', move, { passive: false })
    window.addEventListener('pointerup', finish)
    window.addEventListener('pointercancel', cancel)
    window.addEventListener('blur', cancel)
    window.addEventListener('keydown', key, true)
    document.addEventListener('visibilitychange', visibility)
  })
  onUnmounted(() => {
    cancel()
    window.removeEventListener('pointermove', move)
    window.removeEventListener('pointerup', finish)
    window.removeEventListener('pointercancel', cancel)
    window.removeEventListener('blur', cancel)
    window.removeEventListener('keydown', key, true)
    document.removeEventListener('visibilitychange', visibility)
  })
  return { rectangle, start, click, cancel }
}
