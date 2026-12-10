import { expect, test } from '@playwright/test'
import type { ImageResult, ResultBox } from '../src/features/validation/api'
import { confusionPairs } from '../src/features/validation/confusionPairs'

test('class confusion pairs only residual errors and uses each box once', () => {
  const truth: ResultBox = {
    id: 't',
    category_id: 'a',
    x: 0,
    y: 0,
    width: 0.5,
    height: 0.5,
    status: 'fn',
    confidence: null,
  }
  const prediction: ResultBox = {
    ...truth,
    category_id: 'b',
    status: 'fp',
    confidence: 0.8,
    id: 'high',
    width: 0.25,
  }
  const image: ImageResult = {
    image_id: 'image',
    filename: 'image.png',
    width: 640,
    height: 640,
    elapsed_ms: 1,
    limit_reached: false,
    truth: [truth, { ...truth, id: 'matched', category_id: 'c', status: 'tp' }],
    predictions: [
      { ...prediction, id: 'duplicate', confidence: 0.2, width: 0.5 },
      { ...prediction, id: 'same-class', category_id: 'a', confidence: 1 },
      { ...prediction, id: 'correct', status: 'tp', confidence: 1 },
      { ...prediction, id: 'far', x: 0.7, confidence: 1 },
      prediction,
    ],
  }
  const pairs = confusionPairs(image, 0.5)
  expect(pairs.map((p) => [p.truth.id, p.prediction.id, p.iou])).toEqual([['t', 'high', 0.5]])
  expect(confusionPairs(image, 0.6).map((p) => p.prediction.id)).toEqual(['duplicate'])
  expect(truth.status).toBe('fn')
})
