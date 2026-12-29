import {onUnmounted, ref} from "vue"
import type {Transport} from "../api/types"
import {recentFolders} from "../dialogs/folder/recent-folders"
import {cache} from "../dialogs/session/new-session"
import {activeTabKey} from "../shell/layout"
import type {Store} from "../store/types"

const messageOf = (failure: unknown) => failure instanceof Error ? failure.message : String(failure)

export function useStartup(store: Store, transport: Transport, fake: boolean) {
  const loading = ref(true)
  const error = ref("")

  function fail(failure: unknown) {
    const id = store.state.activeId
    const target = id === null ? undefined : store.state.byId[id]
    if (target) target.notice = {type: "error", text: messageOf(failure)}
    else error.value = messageOf(failure)
  }

  async function load() {
    transport.getSettings().then((defaults) => {
      cache.defaults ??= defaults
      recentFolders.value = defaults.recent_folders ?? []
    }).catch(() => {})
    const [list, catalog] = await Promise.allSettled([transport.listSessions(), store.actions.loadProviders()])
    loading.value = false
    if (catalog.status === "rejected") fail(catalog.reason)
    if (list.status === "rejected") return fail(list.reason)
    const requested = new URLSearchParams(location.search).get("session")
    let saved: string | null = null
    try { saved = localStorage.getItem(activeTabKey(fake)) } catch { /* none saved */ }
    store.dispatch({type: "ui:sessions", sessions: list.value})
    const initial = list.value.find(({id}) => id === requested) ?? list.value.find(({id}) => id === saved) ?? list.value[0]
    if (store.state.activeId === null && initial) store.actions.select(initial.id)
  }

  // Only the open session streams events; the other tabs learn their state from the list.
  let polling = false
  const timer = setInterval(async () => {
    if (document.hidden || loading.value || polling) return
    polling = true
    try {
      const known = new Set(store.state.sessions.map(({id}) => id))
      const rows = await transport.listSessions()
      const current = new Set(store.state.sessions.map(({id}) => id))
      store.dispatch({type: "ui:sessions",
        sessions: rows.filter(({id}) => id !== store.state.activeId && (!known.has(id) || current.has(id)))})
      const open = new Set(rows.map(({id}) => id))
      for (const id of known) {
        if (!open.has(id) && id !== store.state.activeId) store.dispatch({type: "ui:remove", session_id: id})
      }
    } catch { /* the next tick tries again */ }
    finally { polling = false }
  }, 3000)
  onUnmounted(() => clearInterval(timer))

  return {loading, error, load}
}
