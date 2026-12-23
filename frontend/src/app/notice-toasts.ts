import {watch, type Ref} from "vue"
import {dateOf} from "../lib/format"
import type {Notice, Store} from "../store/types"
import {toast} from "../ui/toasts"

function resetCopy({resets_at: at}: Notice) {
  const reset = at == null ? null : dateOf(at)
  return reset && !Number.isNaN(+reset)
    ? "Resets " + reset.toLocaleString(undefined, {weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit"})
    : ""
}

// The notice of the open session and a failed start become toasts. A notice is used up, so another visit does not repeat it.
export function useNoticeToasts(store: Store, error: Ref<string>) {
  watch(() => {
    const id = store.state.activeId
    const session = id === null ? undefined : store.state.byId[id]
    return session?.loading ? null : session?.notice // while the history replays, older notices pass by
  }, (notice) => {
    const id = store.state.activeId
    if (!notice || id === null) return
    store.dispatch({type: "ui:dismiss", session_id: id})
    if (!notice.text || notice.text === "Resumed session.") return
    toast(notice.type === "error" ? "error" : "warning", notice.text, {detail: resetCopy(notice)})
  }, {immediate: true})
  // The start panel waits for the end of the error.
  watch(error, (text) => { if (text) toast("error", text, {onClose: () => { error.value = "" }}) })
}
