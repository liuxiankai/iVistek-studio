import { computed, onScopeDispose, ref, watch } from 'vue'
import { createTheme, type ThemeAccent, type ThemeMode } from '../../theme'

export const appearanceKey = 'ivistek.appearance.v1'
export interface Appearance {
  mode: ThemeMode
  accent: ThemeAccent
}
const defaults: Appearance = { mode: 'light', accent: 'blue' }

export function readAppearance(raw: string | null): Appearance {
  try {
    const value: unknown = JSON.parse(raw ?? 'null')
    if (value && typeof value === 'object' && !Array.isArray(value)) {
      const preference = value as Record<string, unknown>
      if (
        typeof preference.mode === 'string' &&
        typeof preference.accent === 'string' &&
        ['light', 'dark', 'system'].includes(preference.mode) &&
        ['blue', 'purple', 'teal'].includes(preference.accent)
      ) {
        return { mode: preference.mode as ThemeMode, accent: preference.accent as ThemeAccent }
      }
    }
  } catch {
    /* Invalid browser preferences fall back to a usable light theme. */
  }
  return { ...defaults }
}

/** One instance owned by App; changing appearance never remounts the workspace. */
export function useAppearance() {
  let initial = { ...defaults }
  try {
    initial = readAppearance(localStorage.getItem(appearanceKey))
  } catch {
    /* Private/locked storage. */
  }
  const preference = ref(initial)
  const media = window.matchMedia('(prefers-color-scheme: dark)')
  const systemDark = ref(media.matches)
  const scheme = computed(() =>
    preference.value.mode === 'system'
      ? systemDark.value
        ? 'dark'
        : 'light'
      : preference.value.mode,
  )
  const theme = computed(() => createTheme(scheme.value, preference.value.accent))
  watch(
    theme,
    (value) => {
      const root = document.documentElement
      root.dataset.theme = scheme.value
      root.dataset.accent = preference.value.accent
      root.style.colorScheme = scheme.value
      for (const [name, color] of Object.entries(value.tokens))
        root.style.setProperty(`--${name}`, color)
    },
    { immediate: true, flush: 'sync' },
  )

  function update(value: Partial<Appearance>) {
    preference.value = { ...preference.value, ...value }
    try {
      localStorage.setItem(appearanceKey, JSON.stringify(preference.value))
    } catch {
      /* Keep selection for this page even if storage is unavailable. */
    }
  }
  function systemChanged(event: MediaQueryListEvent) {
    systemDark.value = event.matches
  }
  function storageChanged(event: StorageEvent) {
    if (event.key === appearanceKey || event.key === null)
      preference.value = readAppearance(event.newValue)
  }
  media.addEventListener('change', systemChanged)
  window.addEventListener('storage', storageChanged)
  onScopeDispose(() => {
    media.removeEventListener('change', systemChanged)
    window.removeEventListener('storage', storageChanged)
  })
  return { preference, scheme, theme, update }
}
