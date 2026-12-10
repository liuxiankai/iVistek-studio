import type { ImageResult, ResultBox } from './api'

interface ConfusionPair {
  truth: ResultBox
  prediction: ResultBox
  iou: number
}

export function confusionPairs(image: ImageResult, threshold: number): ConfusionPair[] {
  const remaining = new Set(image.truth.filter((box) => box.status === 'fn'))
  const predictions = image.predictions
    .filter((box) => box.status === 'fp')
    .sort((a, b) => (b.confidence ?? 0) - (a.confidence ?? 0))
  const pairs: ConfusionPair[] = []
  for (const prediction of predictions) {
    if (!remaining.size) break
    let best: ConfusionPair | undefined
    for (const truth of remaining) {
      if (prediction.category_id === truth.category_id) continue
      const width =
        Math.min(prediction.x + prediction.width, truth.x + truth.width) -
        Math.max(prediction.x, truth.x)
      const height =
        Math.min(prediction.y + prediction.height, truth.y + truth.height) -
        Math.max(prediction.y, truth.y)
      if (width <= 0 || height <= 0) continue
      const intersection = width * height
      const iou =
        intersection /
        (prediction.width * prediction.height + truth.width * truth.height - intersection)
      if (iou >= threshold && (!best || iou > best.iou)) best = { truth, prediction, iou }
    }
    if (best) {
      remaining.delete(best.truth)
      pairs.push(best)
    }
  }
  return pairs
}
