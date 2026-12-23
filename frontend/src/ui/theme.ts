import {computed, ref} from "vue"

const KEY = "ccb.theme" // index.html reads it too, before the first paint
const THEMES = ["system", "light", "dark"] as const
type Theme = (typeof THEMES)[number]

function saved(): Theme {
  try { return THEMES.find((name) => name === localStorage.getItem(KEY)) ?? "system" } catch { return "system" }
}

export const theme = ref(saved())
export const themeLabel = computed(() => `Theme: ${theme.value[0].toUpperCase()}${theme.value.slice(1)}`)

export function nextTheme() {
  theme.value = THEMES[(THEMES.indexOf(theme.value) + 1) % THEMES.length]
  document.documentElement.dataset.theme = theme.value
  try { localStorage.setItem(KEY, theme.value) } catch { /* private mode */ }
}
