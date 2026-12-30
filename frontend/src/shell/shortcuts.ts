import {reactive} from "vue"

export type ShortcutId = "commands" | "new-chat" | "chat-search" | "tool-search" | "prompt-library" | "tab-next" | "tab-previous"

export interface ShortcutAction {
  id: ShortcutId
  label: string
  /** Words the settings search matches beside the label. */
  alias: string
}

export interface Binding {
  key: string
  /** The platform key: Ctrl on Windows and Linux, Command on a Mac. */
  mod: boolean
  shift: boolean
  alt: boolean
}

export const DEFAULT_BINDINGS: Record<ShortcutId, Binding> = {
  commands: {key: "k", mod: true, shift: false, alt: false},
  "new-chat": {key: "o", mod: true, shift: true, alt: false},
  "chat-search": {key: "f", mod: true, shift: true, alt: false},
  "tool-search": {key: "l", mod: true, shift: true, alt: false},
  "prompt-library": {key: "p", mod: true, shift: true, alt: false},
  "tab-next": {key: "ArrowRight", mod: false, shift: false, alt: true},
  "tab-previous": {key: "ArrowLeft", mod: false, shift: false, alt: true},
}

const ACTIONS: ShortcutAction[] = [
  {id: "commands", label: "Open Commands", alias: "command palette"},
  {id: "new-chat", label: "New chat", alias: "session start"},
  {id: "chat-search", label: "Search this chat", alias: "find in conversation"},
  {id: "tool-search", label: "Search tool calls", alias: "tools files paths"},
  {id: "prompt-library", label: "Insert prompt", alias: "templates library"},
  {id: "tab-next", label: "Next tab", alias: "switch session"},
  {id: "tab-previous", label: "Previous tab", alias: "switch session"},
]

/** Combinations the browser, the operating system or the editors own, so a shortcut may never take them. */
const RESERVED: Binding[] = [
  {key: "Tab", mod: false, shift: false, alt: false},
  {key: "Enter", mod: false, shift: false, alt: false},
  {key: "Escape", mod: false, shift: false, alt: false},
  {key: "Backspace", mod: false, shift: false, alt: false},
  {key: "Delete", mod: false, shift: false, alt: false},
  {key: " ", mod: false, shift: false, alt: false},
  {key: "Tab", mod: true, shift: false, alt: false},
  {key: "Tab", mod: true, shift: true, alt: false},
  {key: "w", mod: true, shift: false, alt: false},
  {key: "w", mod: true, shift: true, alt: false},
  {key: "t", mod: true, shift: false, alt: false},
  {key: "t", mod: true, shift: true, alt: false},
  {key: "n", mod: true, shift: false, alt: false},
  {key: "n", mod: true, shift: true, alt: false},
  {key: "r", mod: true, shift: false, alt: false},
  {key: "l", mod: true, shift: false, alt: false},
  {key: "z", mod: true, shift: false, alt: false},
  {key: "z", mod: true, shift: true, alt: false},
  {key: "y", mod: true, shift: false, alt: false},
  {key: "a", mod: true, shift: false, alt: false},
  {key: "c", mod: true, shift: false, alt: false},
  {key: "v", mod: true, shift: false, alt: false},
  {key: "x", mod: true, shift: false, alt: false},
  {key: "c", mod: true, shift: true, alt: false},
  {key: "i", mod: true, shift: true, alt: false},
  {key: "j", mod: true, shift: true, alt: false},
  {key: "p", mod: true, shift: false, alt: false},
  {key: "F5", mod: false, shift: false, alt: false},
  {key: "F11", mod: false, shift: false, alt: false},
  {key: "F12", mod: false, shift: false, alt: false},
  {key: "F4", mod: false, shift: false, alt: true},
]

const MODIFIER_KEYS = new Set(["Control", "Shift", "Alt", "Meta", "AltGraph", "CapsLock", "OS", "Dead", "Process"])

export function isMac(): boolean {
  return typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent || "")
}

const normalizeKey = (key: string) => key.length === 1 ? key.toLowerCase() : key

/** The platform key of an event: Command on a Mac, Ctrl elsewhere. */
export function hasMod(event: Pick<KeyboardEvent, "ctrlKey" | "metaKey">): boolean {
  return isMac() ? event.metaKey : event.ctrlKey
}

/** True when the other key (Ctrl on a Mac, Command elsewhere) is held, which is outside the shortcut model. */
function hasOtherMod(event: Pick<KeyboardEvent, "ctrlKey" | "metaKey">): boolean {
  return isMac() ? event.ctrlKey : event.metaKey
}

/** Whether a keyboard event matches a saved binding exactly. */
export function matchesBinding(binding: Binding, event: Pick<KeyboardEvent, "key" | "ctrlKey" | "shiftKey" | "altKey" | "metaKey">): boolean {
  if (!binding.key || event.altKey !== binding.alt || event.shiftKey !== binding.shift) return false
  return normalizeKey(event.key) === normalizeKey(binding.key) && hasMod(event) === binding.mod && !hasOtherMod(event)
}

/** The shown form of a binding: Ctrl on Windows and Linux, ⌘ on a Mac. */
export function bindingLabel(binding: Binding, mac = isMac()): string {
  if (!binding.key) return "Unset"
  const parts: string[] = []
  if (binding.mod) parts.push(mac ? "⌘" : "Ctrl")
  if (binding.alt) parts.push(mac ? "⌥" : "Alt")
  if (binding.shift) parts.push(mac ? "⇧" : "Shift")
  const key = binding.key === "ArrowRight" ? "→" : binding.key === "ArrowLeft" ? "←"
    : binding.key === " " ? "Space" : binding.key.length === 1 ? binding.key.toUpperCase() : binding.key
  parts.push(key)
  return parts.join(mac ? "" : "+")
}

export function sameBinding(a: Binding, b: Binding): boolean {
  return normalizeKey(a.key) === normalizeKey(b.key) && a.mod === b.mod && a.shift === b.shift && a.alt === b.alt
}

/** A binding made from one key press, or null while it carries only modifiers (they are not a shortcut). */
export function bindingFromEvent(event: Pick<KeyboardEvent, "key" | "ctrlKey" | "shiftKey" | "altKey" | "metaKey">): Binding | null {
  if (MODIFIER_KEYS.has(event.key) || !event.key || hasOtherMod(event)) return null
  return {key: normalizeKey(event.key), mod: hasMod(event), shift: event.shiftKey, alt: event.altKey}
}

export function isReserved(binding: Binding): boolean {
  if (!binding.key) return false
  // A plain character would take typing away from every field; a plain arrow or function key is not a shortcut either.
  if (!binding.mod && !binding.alt) return true
  return RESERVED.some((each) => sameBinding(each, binding))
}

/** Every action whose binding collides with `binding`, leaving out `except` (the one being edited). */
export function collisions(bindings: Readonly<Record<ShortcutId, Binding>>, binding: Binding, except?: ShortcutId): ShortcutAction[] {
  if (!binding.key) return []
  return ACTIONS.filter(({id}) => id !== except && sameBinding(bindings[id], binding))
}

export interface ShortcutScope {
  readonly scope: "device" | "memory"
  readonly bindings: Record<ShortcutId, Binding>
  /** Writes the change and returns false when it could not be saved (it still applies for now). */
  saveBindings(value: Record<ShortcutId, Binding>): boolean
}

const LOOPBACK = new Set(["localhost", "127.0.0.1", "::1"])
const STORAGE_KEY = (scope: string) => `ccb.shortcuts.v1.${scope}`
const memory = new Map<string, string>()

export function shortcutScope(hostname: string = typeof window === "undefined" ? "" : window.location.hostname): "device" | "memory" {
  const bare = (hostname ?? "").replace(/^\[|\]$/g, "")
  return bare && LOOPBACK.has(bare) ? "device" : "memory"
}

function read(scope: "device" | "memory"): Partial<Record<ShortcutId, Binding>> {
  try {
    const raw = scope === "device" ? localStorage.getItem(STORAGE_KEY(scope)) : memory.get(STORAGE_KEY(scope)) ?? null
    if (!raw) return {}
    const parsed = JSON.parse(raw) as unknown
    return parsed && typeof parsed === "object" && !Array.isArray(parsed) ? parsed as Partial<Record<ShortcutId, Binding>> : {}
  } catch { return {} }
}

function plainBinding(value: unknown): Binding | null {
  if (!value || typeof value !== "object") return null
  const {key, mod, shift, alt} = value as Record<string, unknown>
  if (typeof key !== "string") return null
  return {key: normalizeKey(key), mod: mod === true, shift: shift === true, alt: alt === true}
}

function complete(saved: Partial<Record<ShortcutId, Binding>>): Record<ShortcutId, Binding> {
  const result = {} as Record<ShortcutId, Binding>
  for (const {id} of ACTIONS) result[id] = plainBinding(saved[id]) ?? {...DEFAULT_BINDINGS[id]}
  return result
}

let shared: ShortcutScope | undefined

/** The app-wide shortcut store. Localhost keeps it on this device; a shared server keeps it in memory. */
export function shortcutSettings(): ShortcutScope {
  if (shared) return shared
  const scope = shortcutScope()
  const state = reactive({bindings: complete(read(scope))})
  shared = {
    scope,
    get bindings() { return state.bindings },
    saveBindings(value) {
      let ok = true
      try {
        const text = JSON.stringify(value)
        if (scope === "device") localStorage.setItem(STORAGE_KEY(scope), text)
        else memory.set(STORAGE_KEY(scope), text)
      } catch { ok = false }
      state.bindings = complete(value)
      return ok
    },
  }
  return shared
}

/** Forget the shared store (tests and sign-out). */
export function resetShortcutSettings() {
  shared = undefined
}

/** Signing out ends a shared server's session: its in-memory shortcuts go, saved device choices stay. */
export function clearShortcutMemory(): void {
  if (shared?.scope !== "memory") return
  memory.delete(STORAGE_KEY("memory"))
  resetShortcutSettings()
}

export const shortcutActions = (): readonly ShortcutAction[] => ACTIONS

/** The shown hint of one action, from the same bindings the handler reads, so a change shows at once. */
export function hintFor(id: ShortcutId): string {
  return bindingLabel(shortcutSettings().bindings[id])
}
