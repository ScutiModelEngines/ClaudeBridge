import {useDialogs} from "../../ui/dialogs"

const dialogs = useDialogs()
let pending: ((folder: string | null) => void) | null = null

export const isSandbox = (folder: string) => folder.startsWith("forge://")
export const workspaceOf = (sandbox: string) => `forge://${sandbox}/workspace`
export const sandboxOf = (folder: string) => folder.slice("forge://".length).split("/")[0]

export function answerSandbox(folder: string | null) {
  const resolve = pending
  pending = null
  dialogs.close("sandbox")
  resolve?.(folder)
}

/** The workspace of the chosen sandbox, "" for this computer, null when nothing was chosen. */
export function chooseSandbox(current: string): Promise<string | null> {
  answerSandbox(null)
  return new Promise((resolve) => {
    pending = resolve
    dialogs.open("sandbox", current)
  })
}
