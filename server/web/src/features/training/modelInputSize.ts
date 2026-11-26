export function validInputSize(value: number | undefined): number | null {
  return value != null &&
    Number.isInteger(value) &&
    value >= 64 &&
    value <= 1280 &&
    value % 32 === 0
    ? value
    : null
}

export function inputSizeOptions(trainingSize: number | undefined) {
  const size = validInputSize(trainingSize)
  return [...new Set([320, 640, 960, 1280, ...(size ? [size] : [])])]
    .sort((a, b) => a - b)
    .map((value) => ({ label: String(value), value }))
}
