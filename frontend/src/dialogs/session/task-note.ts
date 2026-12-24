import {reactive, readonly} from "vue"
import type {Transport} from "../../api/types"
import {toast} from "../../ui/toasts"

const state = reactive({text: ""})

// Progress shown by TaskToast in the corner.
export const taskNoteState = readonly(state)

let queued = 0
let chain = Promise.resolve()

const progress = () => "Deleting " + queued + (queued === 1 ? " conversation…" : " conversations…")

// Rows leave the list at once; the Recycle Bin work queues here, so it goes on after the dialog closes.
export function queueHistoryDelete(api: Transport, ids: readonly string[], refused?: () => void): Promise<void> {
  queued += ids.length
  state.text = progress()
  chain = chain.then(async () => {
    let failed = 0
    for (const id of ids) {
      try { await api.deleteHistory(id) } catch { failed++ }
      queued--
      state.text = queued > 0 ? progress() : ""
    }
    if (failed) {
      toast("error", failed + (failed === 1 ? " conversation was" : " conversations were") + " not deleted (open in a session, or the Recycle Bin refused).")
      refused?.()
    }
  })
  return chain
}
