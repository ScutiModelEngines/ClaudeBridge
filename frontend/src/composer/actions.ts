import {reactive} from "vue"
import type {Store} from "../store/types"

// Operations in flight per session, shared so every composer part blocks the same buttons.
const pending = reactive(new Map<string, Set<string>>())

export function actionPending(id: string | null, kind: string): boolean {
  return id !== null && pending.get(id)?.has(kind) === true
}

export async function runAction(store: Store, kind: string, operation: (id: string) => unknown): Promise<boolean> {
  const id = store.state.activeId
  if (id === null || actionPending(id, kind)) return false
  if (!pending.has(id)) pending.set(id, new Set())
  pending.get(id)!.add(kind)
  try {
    await operation(id)
    return true
  } catch (error) {
    const target = store.state.byId[id]
    if (target) target.notice = {type: "error", text: error instanceof Error ? error.message : String(error)}
    return false
  } finally {
    pending.get(id)?.delete(kind)
    if (!pending.get(id)?.size) pending.delete(id)
  }
}
