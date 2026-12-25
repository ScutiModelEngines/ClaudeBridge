import type {Transport} from "../../api/types"
import {useDialogs} from "../../ui/dialogs"

const dialogs = useDialogs()
let pending: ((path: string | null) => void) | null = null

export function answerFolder(path: string | null) {
  const resolve = pending
  pending = null
  dialogs.close("folder")
  resolve?.(path)
}

/** Windows opens its own folder dialog. The server version sends a listing instead, for FolderDialog. */
export async function chooseFolder(api: Pick<Transport, "pickFolder">, start: string): Promise<string | null> {
  const {path, listing} = await api.pickFolder(start)
  if (!listing) return path
  answerFolder(null)
  return new Promise((resolve) => {
    pending = resolve
    dialogs.open("folder", listing)
  })
}
