import {inject, ref} from "vue"
import type {HistoryRow} from "../api/types"
import {queueHistoryDelete} from "../dialogs/session/task-note"
import {StoreKey, TransportKey} from "../store/types"
import {toastError} from "../ui/toasts"

// Shared by the side panel and the new chat page, so the second one shows its list at once.
const rows = ref<HistoryRow[]>()
const failed = ref(false)
const opening = ref<string>()
const leaving = new Set<string>()

/** The newest saved chats of all folders, and opening one of them again. */
export function useSavedChats() {
  const store = inject(StoreKey)!
  const api = inject(TransportKey)!

  async function load() {
    failed.value = false
    try {
      rows.value = (await api.listHistory()).filter(({id}) => !leaving.has(id))
    } catch {
      failed.value = !rows.value
    }
  }

  async function resume(id: string): Promise<boolean> {
    if (opening.value) return false
    opening.value = id
    try {
      await store.actions.createSession({resume: id})
      return true
    } catch (failure) {
      toastError(failure)
      return false
    } finally {
      opening.value = undefined
    }
  }

  /** To the Recycle Bin in the background; the rows go at once, and one that is refused comes back. */
  async function remove(ids: readonly string[]) {
    for (const id of ids) leaving.add(id)
    rows.value = rows.value?.filter(({id}) => !leaving.has(id))
    await queueHistoryDelete(api, ids)
    for (const id of ids) leaving.delete(id)
    await load()
  }

  return {rows, failed, opening, load, resume, remove}
}
