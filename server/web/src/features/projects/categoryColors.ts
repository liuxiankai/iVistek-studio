/** Stable suggestions; never reuse a color already present in this project. */
export const categoryPalette = [
  '#3468db',
  '#327b5b',
  '#b86925',
  '#8b5cc7',
  '#bc433e',
  '#337f91',
  '#bd5084',
  '#7b8430',
  '#5372a3',
  '#9d6548',
  '#268577',
  '#a16abb',
]

export function unusedCategoryColor(used: Set<string>): string {
  const preset = categoryPalette.find((color) => !used.has(color))
  if (preset) return preset
  // A full-cycle traversal of RGB space avoids collisions even after the palette is exhausted.
  for (let index = 0; index <= used.size; index++) {
    const color = `#${((0x397baf + index * 0x9e3779) & 0xffffff).toString(16).padStart(6, '0')}`
    if (!used.has(color)) return color
  }
  throw new Error('无法分配新的类别颜色')
}
