import { ref, computed } from 'vue'

// Keep the key and fallback logic in sync with the inline script in index.html
const STORAGE_KEY = 'app-theme'

// Accessing localStorage can throw (blocked storage, some private modes)
const readStored = () => {
  try {
    const value = localStorage.getItem(STORAGE_KEY)
    return value === 'light' || value === 'dark' ? value : null
  } catch {
    return null
  }
}

const media = window.matchMedia?.('(prefers-color-scheme: dark)')
const systemTheme = () => (media?.matches ? 'dark' : 'light')

const stored = readStored()
// Module-level state so every caller shares one theme
const theme = ref(stored || systemTheme())
// Tracked in memory too, so an explicit choice sticks even when it cannot be saved
let hasChosen = stored !== null

const applyTheme = (value) => {
  theme.value = value
  // theme.css keys both the color tokens and color-scheme off this attribute
  document.documentElement.setAttribute('data-theme', value)
}

applyTheme(theme.value)

// Follow OS changes only until the user picks a theme. Only the toggle writes to
// storage, so an untouched app keeps tracking the OS across reloads.
media?.addEventListener?.('change', () => {
  if (!hasChosen) applyTheme(systemTheme())
})

export function useTheme() {
  const toggleTheme = () => {
    applyTheme(theme.value === 'dark' ? 'light' : 'dark')
    hasChosen = true
    try {
      localStorage.setItem(STORAGE_KEY, theme.value)
    } catch {
      // Not persisted; the choice still applies for this session
    }
  }

  return {
    isDark: computed(() => theme.value === 'dark'),
    toggleTheme
  }
}
