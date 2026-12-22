import {reactive, readonly} from "vue"
import type {Transport} from "../../api/types"

const state = reactive({text: "", busy: false})
let hideTimer: ReturnType<typeof setTimeout> | undefined

// Corner note shown by TaskToast; a note without a spinner hides itself.
export function taskNote(text: string, busy = false) {
  clearTimeout(hideTimer)
  state.text = text
  state.busy = busy
  if (text && !busy) hideTimer = setTimeout(() => { state.text = "" }, 6000)
}
export const taskNoteState = readonly(state)

let queued = 0
let chain = Promise.resolve()

const progress = () => "Deleting " + queued + (queued === 1 ? " conversation…" : " conversations…")

// Rows leave the list at once; the Recycle Bin work queues here, so it goes on after the dialog closes.
export function queueHistoryDelete(api: Transport, ids: readonly string[], refused: () => void) {
  queued += ids.length
  taskNote(progress(), true)
  chain = chain.then(async () => {
    let failed = 0
    for (const id of ids) {
      try { await api.deleteHistory(id) } catch { failed++ }
      queued--
      if (queued > 0) taskNote(progress(), true)
    }
    if (failed) {
      taskNote(failed + (failed === 1 ? " conversation was" : " conversations were") + " not deleted (open in a session, or the Recycle Bin refused).")
      refused()
    } else if (queued === 0) taskNote("")
  })
}
