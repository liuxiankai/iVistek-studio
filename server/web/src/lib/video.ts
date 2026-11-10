export const maxVideoFps = 30

export function videoWidthOptions(current: number) {
  const labels: Record<number, string> = {
    640: '640 像素 · 省带宽',
    960: '960 像素 · 流畅',
    1280: '1280 像素 · 720p',
    1920: '1920 像素 · 1080p',
    2560: '2560 像素 · 2K',
  }
  return [...new Set([640, 960, 1280, 1920, 2560, current])]
    .sort((a, b) => a - b)
    .map((value) => ({ value, label: labels[value] ?? `${value} 像素` }))
}
