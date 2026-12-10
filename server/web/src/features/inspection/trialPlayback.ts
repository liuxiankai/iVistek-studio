/** Play the original video between sampled frames, using only confirmed results. */
export function trialPlayback(
  video: HTMLVideoElement,
  fps: number,
  total: number,
  select: (index: number) => void,
  startIndex: number,
) {
  let available = startIndex
  let animation = 0
  let previous = performance.now()
  let secondsPerSample = 1 / fps
  let closed = false
  let playError: unknown
  video.pause()
  video.currentTime = startIndex / fps
  function tick() {
    if (closed) return
    if (available) {
      const index = Math.floor(video.currentTime * fps)
      select(Math.min(index, available - 1))
      if (index >= available && available < total) video.pause()
    }
    animation = requestAnimationFrame(tick)
  }
  tick()
  function push(count: number) {
    const now = performance.now()
    if (count > 1) secondsPerSample = 0.7 * secondsPerSample + (0.3 * (now - previous)) / 1000
    previous = now
    available = count
    const buffered = count / fps - video.currentTime
    if (count === total || buffered >= Math.min(0.8, 3 / fps)) {
      video.playbackRate =
        count === total ? 1 : Math.min(1, Math.max(0.25, 0.9 / (fps * secondsPerSample)))
      if (video.paused && !video.ended)
        void video.play().catch((error: unknown) => {
          playError = error
        })
    }
  }
  return {
    push,
    async drain(signal: AbortSignal) {
      while (!video.ended && !closed) {
        signal.throwIfAborted()
        if (playError || video.error) throw Error('无法播放试运行录像')
        await new Promise((resolve) => setTimeout(resolve, 80))
      }
    },
    stop() {
      if (closed) return
      closed = true
      cancelAnimationFrame(animation)
      video.pause()
      video.playbackRate = 1
    },
  }
}
