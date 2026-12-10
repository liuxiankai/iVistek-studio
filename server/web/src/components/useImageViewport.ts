import { state as ref, type Cell as Ref } from '../lib/viewModel'

export function useImageViewport(view: Ref<{ zoom: number; x: number; y: number }>) {
  const viewport = ref<HTMLElement>()
  let drag: { x: number; y: number; originX: number; originY: number } | null = null
  function setZoom(value: number) {
    const zoom = Math.min(8, Math.max(1, value))
    view.value = zoom === 1 ? { zoom, x: 0, y: 0 } : { ...view.value, zoom }
  }
  function wheel(event: WheelEvent | React.WheelEvent) {
    const zoom = Math.min(8, Math.max(1, view.value.zoom * (event.deltaY > 0 ? 0.9 : 1.1)))
    setZoom(zoom)
  }
  function pointerDown(event: PointerEvent | React.PointerEvent) {
    if (event.button !== 0) return
    drag = { x: event.clientX, y: event.clientY, originX: view.value.x, originY: view.value.y }
    ;(event.currentTarget as HTMLElement).setPointerCapture(event.pointerId)
  }
  function pointerMove(event: PointerEvent | React.PointerEvent) {
    if (!drag || !viewport.value) return
    // Relative offsets keep both comparison canvases aligned across different viewport sizes.
    view.value = {
      ...view.value,
      x: drag.originX + (event.clientX - drag.x) / viewport.value.clientWidth,
      y: drag.originY + (event.clientY - drag.y) / viewport.value.clientHeight,
    }
  }
  function stopDrag() {
    drag = null
  }
  return { viewport, wheel, pointerDown, pointerMove, stopDrag, setZoom }
}
