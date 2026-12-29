import { reactive } from "vue"

export type DialogName =
  | "new-session" | "settings" | "end-session" | "confirm"
  | "attachment-preview" | "info" | "share" | "mcp"
  | "connections" | "workflow" | "environment" | "folder" | "sandbox" | "password"
  | "prompt-library"

export interface ConfirmOptions {
  title: string
  text: string
  label?: string
  danger?: boolean
  run: () => Promise<void> | void
}

const state = reactive<Partial<Record<DialogName, {open: boolean; payload?: unknown}>>>({})
let pendingResolve: ((answer: boolean) => void) | null = null

function open(name: DialogName, payload?: unknown) {
  state[name] = {open: true, payload}
}

function close(name: DialogName) {
  if (name === "confirm") resolveConfirm(false)
  else if (state[name]) state[name]!.open = false
}

function isOpen(name: DialogName) {
  return state[name]?.open === true
}

export function askConfirm(options: ConfirmOptions): Promise<boolean> {
  resolveConfirm(false)
  return new Promise((resolve) => {
    pendingResolve = resolve
    open("confirm", {...options, danger: options.danger ?? true})
  })
}

export function resolveConfirm(answer: boolean) {
  const resolve = pendingResolve
  pendingResolve = null
  if (state.confirm) state.confirm.open = false
  resolve?.(answer)
}

export function useDialogs() {
  return {state, open, close, isOpen, askConfirm, resolveConfirm}
}
