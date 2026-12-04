import { test, expect, type Page } from '@playwright/test'
import { createTheme, accentOptions } from '../src/theme'

const key = 'ivistek.appearance.v1'
const project = { id: 'a'.repeat(32), name: '装配检测项目', description: '现场图片、标注与模型管理', image_count: 1200, category_count: 8, archived: false, task: 'detect', created_at: '2026-11-13T00:00:00Z', updated_at: '2026-11-13T00:00:00Z' }
async function setup(page: Page) {
  await page.route('**/api/**', route => {
    const path = new URL(route.request().url()).pathname
    if (path === '/api/projects') return route.fulfill({ json: { items: [project], total: 1 } })
    return route.fulfill({ json: { items: [], total: 0 } })
  })
  await page.goto('/projects')
  await expect(page.getByRole('heading', { name: project.name })).toBeVisible()
}
async function openAppearance(page: Page) {
  await page.getByRole('button', { name: '外观设置', exact: true }).click()
  return page.getByRole('region', { name: '主题设置' })
}
function luminance(hex: string) {
  const values = hex.slice(1).match(/../g)!.map(value => {
    const channel = parseInt(value, 16) / 255
    return channel <= .04045 ? channel / 12.92 : ((channel + .055) / 1.055) ** 2.4
  })
  return values[0]! * .2126 + values[1]! * .7152 + values[2]! * .0722
}
function contrast(a: string, b: string) {
  const [first, second] = [luminance(a), luminance(b)].sort((x, y) => y - x)
  return (first! + .05) / (second! + .05)
}

test('all color combinations keep content and action text readable', () => {
  for (const mode of ['light', 'dark'] as const) for (const accent of accentOptions) {
    const { tokens } = createTheme(mode, accent.value)
    for (const foreground of [tokens.text, tokens['text-secondary'], tokens.muted, tokens.subtle]) {
      for (const background of [tokens.canvas, tokens.surface, tokens['surface-soft']]) {
        expect(contrast(foreground, background), `${mode}/${accent.value}: ${foreground} on ${background}`).toBeGreaterThanOrEqual(4.5)
      }
    }
    for (const [fg, bg] of [[tokens.accent, tokens['accent-soft']], [tokens['on-accent'], tokens.accent], [tokens.danger, tokens['danger-soft']], [tokens.success, tokens['success-soft']]]) {
      expect(contrast(fg!, bg!)).toBeGreaterThanOrEqual(4.5)
    }
  }
})

test('switch appearance without losing input, persist reload, navigate and use keyboard', async ({ page }) => {
  const errors: string[] = []
  page.on('pageerror', error => errors.push(error.message))
  await setup(page)
  const sidebar = page.locator('.sidebar')
  const activeLink = sidebar.getByRole('link', { name: '项目管理', exact: true })
  await expect(sidebar).toHaveCSS('background-color', 'rgb(255, 255, 255)')
  await expect(activeLink).toHaveCSS('background-color', 'rgb(227, 236, 255)')
  await page.getByRole('textbox', { name: '搜索项目' }).fill('未提交的搜索')
  const panel = await openAppearance(page)
  await panel.getByRole('button', { name: '深色', exact: true }).click()
  await panel.getByRole('button', { name: '紫色主题' }).click()
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
  await expect(page.locator('html')).toHaveAttribute('data-accent', 'purple')
  await expect(sidebar).toHaveCSS('background-color', 'rgb(28, 31, 38)')
  await expect(activeLink).toHaveCSS('background-color', 'rgb(68, 54, 96)')
  await expect(page.getByRole('textbox', { name: '搜索项目' })).toHaveValue('未提交的搜索')
  await page.keyboard.press('Escape')
  await expect(panel).toBeHidden()
  await expect(page.getByRole('button', { name: '外观设置', exact: true })).toBeFocused()
  await page.reload()
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
  await expect(page.locator('html')).toHaveAttribute('data-accent', 'purple')
  await page.getByRole('link', { name: '检测记录', exact: true }).click()
  await expect(page.getByRole('heading', { name: '检测记录', exact: true })).toBeVisible()
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
  expect(errors).toEqual([])
})

test('system changes apply only in automatic mode and tabs synchronize without remounting dialogs', async ({ page, context }) => {
  await page.emulateMedia({ colorScheme: 'light' })
  await setup(page)
  const second = await context.newPage()
  await setup(second)
  await page.bringToFront()
  const panel = await openAppearance(page)
  await panel.getByRole('button', { name: '跟随系统' }).click()
  await page.emulateMedia({ colorScheme: 'dark' })
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
  await page.emulateMedia({ colorScheme: 'light' })
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light')
  await page.keyboard.press('Escape')
  await page.getByRole('button', { name: '创建项目', exact: true }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('textbox', { name: '项目名称', exact: true }).fill('尚未保存的项目')
  await second.bringToFront()
  const otherPanel = await openAppearance(second)
  await otherPanel.getByRole('button', { name: '深色', exact: true }).click()
  await otherPanel.getByRole('button', { name: '青绿主题' }).click()
  await page.bringToFront()
  await expect(page.locator('html')).toHaveAttribute('data-accent', 'teal')
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
  await expect(dialog.getByRole('textbox', { name: '项目名称', exact: true })).toHaveValue('尚未保存的项目')
  await expect(dialog).toHaveCSS('background-color', 'rgb(28, 31, 38)')
  await page.emulateMedia({ colorScheme: 'light' })
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
  await second.evaluate(key => localStorage.removeItem(key), key)
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light')
  await expect(dialog.getByRole('textbox', { name: '项目名称', exact: true })).toHaveValue('尚未保存的项目')
  await second.close()
})

test('invalid or unavailable browser storage never prevents opening or switching themes', async ({ page }) => {
  await page.addInitScript(key => {
    localStorage.setItem(key, '{broken')
    Storage.prototype.setItem = () => { throw new DOMException('Storage disabled', 'SecurityError') }
    Storage.prototype.getItem = () => { throw new DOMException('Storage disabled', 'SecurityError') }
  }, key)
  await setup(page)
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light')
  const panel = await openAppearance(page)
  await panel.getByRole('button', { name: '深色', exact: true }).click()
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
})

test('invalid stored values fall back to light blue', async ({ page }) => {
  await page.addInitScript(key => localStorage.setItem(key, JSON.stringify({ mode: ['dark'], accent: 'invalid' })), key)
  await setup(page)
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light')
  await expect(page.locator('html')).toHaveAttribute('data-accent', 'blue')
})

for (const mode of ['light', 'dark'] as const) for (const accent of accentOptions) {
  test(`Material ${mode} ${accent.value} surfaces, menu and dialog`, async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 1000 })
    await setup(page)
    const panel = await openAppearance(page)
    await panel.getByRole('button', { name: mode === 'dark' ? '深色' : '浅色', exact: true }).click()
    await panel.getByRole('button', { name: `${accent.label}主题` }).click()
    await expect(page.locator('html')).toHaveAttribute('data-theme', mode)
    const expected = mode === 'dark' ? 'rgb(28, 31, 38)' : 'rgb(255, 255, 255)'
    expect(await page.locator('.project-card').evaluate(node => getComputedStyle(node).backgroundColor)).toBe(expected)
    await page.screenshot({ path: `var/verification/material-${mode}-${accent.value}.png`, animations: 'disabled' })
    await page.keyboard.press('Escape')
    await page.getByRole('button', { name: '创建项目', exact: true }).click()
    await expect(page.getByRole('dialog')).toBeVisible()
    expect(await page.getByRole('dialog').evaluate(node => getComputedStyle(node).backgroundColor)).toBe(expected)
    await expect(page.getByRole('textbox', { name: '项目名称', exact: true })).toBeEditable()
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  })
}
