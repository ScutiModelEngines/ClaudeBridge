import {inject, ref} from "vue"
import type {HistoryRow} from "../api/types"
import {queueHistoryDelete} from "../dialogs/session/task-note"
import {StoreKey, TransportKey} from "../store/types"
import {toastError} from "../ui/toasts"

// Shared by the side panel, the new chat page and the Continue list: a chat deleted in one leaves all of them.
const rows = ref<HistoryRow[]>()
const failed = ref(false)
const opening = ref<string>()
const leaving = new Set<string>()
let loads = 0

export function useSavedChats() {
  const store = inject(StoreKey)!
  const api = inject(TransportKey)!

  async function load() {
    const mine = ++loads
    failed.value = false
    try {
      const list = await api.listHistory()
      if (mine === loads) rows.value = list.filter(({id}) => !leaving.has(id)) // an older answer can still hold deleted chats
    } catch {
      if (mine === loads) failed.value = !rows.value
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
