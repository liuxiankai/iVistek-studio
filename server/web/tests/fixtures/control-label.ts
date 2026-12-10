import type { Locator } from '@playwright/test'

/** Click the visible label associated with a small checkbox or switch. */
export function controlLabel(input: Locator) {
  return input.locator('xpath=ancestor::label[1]')
}
