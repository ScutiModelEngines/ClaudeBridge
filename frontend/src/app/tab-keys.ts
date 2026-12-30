import {onMounted, onUnmounted} from "vue"
import {useLayout} from "../shell/layout"
import {tabSessions} from "../shell/new-chats"
import {tabItems} from "../shell/tab-layout"
import type {Store} from "../store/types"
import {matchesBinding, shortcutSettings} from "../shell/shortcuts"

export function useTabKeys(store: Store, fake: boolean) {
  function onKeydown(event: KeyboardEvent) {
    if (event.isComposing || event.defaultPrevented || document.querySelector("dialog:modal")) return
    const {bindings} = shortcutSettings()
    const step = matchesBinding(bindings["tab-next"], event) ? 1 : matchesBinding(bindings["tab-previous"], event) ? -1 : 0
    if (!step) return
    const order = [...tabItems(tabSessions(store.state), useLayout(fake)).values()].flat()
    if (!order.length) return
    event.preventDefault()
    const at = order.findIndex(({id}) => id === store.state.activeId)
    // A new chat has no tab: it counts as standing past the last one.
    const next = at < 0 ? (step > 0 ? 0 : order.length - 1) : (at + step + order.length) % order.length
    store.actions.select(order[next].id)
  }
  onMounted(() => document.addEventListener("keydown", onKeydown))
  onUnmounted(() => document.removeEventListener("keydown", onKeydown))
}
