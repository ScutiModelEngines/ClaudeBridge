import {inject, ref} from "vue"
import type {HistoryRow} from "../api/types"
import {StoreKey, TransportKey} from "../store/types"
import {toastError} from "../ui/toasts"

// Shared by the side panel and the new chat page, so the second one shows its list at once.
const rows = ref<HistoryRow[]>()
const failed = ref(false)
const opening = ref<string>()

/** The newest saved chats of all folders, and opening one of them again. */
export function useSavedChats() {
  const store = inject(StoreKey)!
  const api = inject(TransportKey)!

  async function load() {
    failed.value = false
    try {
      rows.value = await api.listHistory()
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

  return {rows, failed, opening, load, resume}
}
