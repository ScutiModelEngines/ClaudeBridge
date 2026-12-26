import {reactive} from "vue"
import type {Store} from "../store/types"

const pending = reactive(new Map<string, Set<string>>())
const rewinds = new Map<string, Promise<unknown>>()

/** Resolves when no retry or edit is rewinding the conversation; rejects with its error when that failed. */
export const rewindDone = (id: string): Promise<unknown> | undefined => rewinds.get(id)

export function actionPending(id: string | null, kind: string): boolean {
  return id !== null && pending.get(id)?.has(kind) === true
}

export async function runAction(store: Store, kind: string, operation: (id: string) => unknown): Promise<boolean> {
  const id = store.state.activeId
  if (id === null || actionPending(id, kind)) return false
  if (!pending.has(id)) pending.set(id, new Set())
  pending.get(id)!.add(kind)
  const work = (async () => operation(id))()
  const rewinding = kind === "retry" || kind === "edit"
  if (rewinding) rewinds.set(id, work)
  try {
    await work
    return true
  } catch (error) {
    const target = store.state.byId[id]
    if (target) target.notice = {type: "error", text: error instanceof Error ? error.message : String(error)}
    return false
  } finally {
    if (rewinding) rewinds.delete(id)
    pending.get(id)?.delete(kind)
    if (!pending.get(id)?.size) pending.delete(id)
  }
}
