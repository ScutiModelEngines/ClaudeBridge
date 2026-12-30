import {onMounted, onUnmounted} from "vue"
import {matchesBinding, shortcutSettings, type ShortcutId} from "./shortcuts"

type PageShortcut = "commands" | "new-chat" | "chat-search" | "tool-search" | "prompt-library"
export type ShortcutTargets = Record<PageShortcut, () => void>

const PAGE_SHORTCUTS: PageShortcut[] = ["commands", "new-chat", "chat-search", "tool-search", "prompt-library"]
const FIELD = "textarea, input, select, [contenteditable], prompt-field"

/** One listener for the page shortcuts. Tab keys have their own listener in app/tab-keys.ts. */
export function useShortcuts(targets: ShortcutTargets) {
  function onKeydown(event: KeyboardEvent) {
    if (event.isComposing || event.keyCode === 229 || event.defaultPrevented) return
    const bindings = shortcutSettings().bindings
    const id = PAGE_SHORTCUTS.find((each) => matchesBinding(bindings[each], event))
    if (!id) return
    // A modal owns the keyboard while it is open.
    if (document.querySelector("dialog[open], dialog:modal")) return
    const binding = bindings[id]
    // A plain key belongs to the field it is typed in; a chord with the platform key or Alt still runs.
    if (!binding.mod && !binding.alt && document.activeElement?.matches(FIELD)) return
    event.preventDefault()
    targets[id]()
  }

  onMounted(() => window.addEventListener("keydown", onKeydown))
  onUnmounted(() => window.removeEventListener("keydown", onKeydown))
}

export type {ShortcutId}
