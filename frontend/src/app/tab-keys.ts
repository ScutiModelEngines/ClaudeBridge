import {onMounted, onUnmounted} from "vue"
import {useLayout} from "../shell/layout"
import {tabSessions} from "../shell/new-chats"
import {tabItems} from "../shell/tab-layout"
import type {Store} from "../store/types"

// Alt+Right opens the next tab, Alt+Left the previous one, in the order shown.
export function useTabKeys(store: Store, fake: boolean) {
  function onKeydown(event: KeyboardEvent) {
    if (!event.altKey || event.ctrlKey || event.metaKey || event.shiftKey || document.querySelector("dialog:modal")) return
    const step = ({ArrowRight: 1, ArrowLeft: -1} as Record<string, number>)[event.key]
    const order = [...tabItems(tabSessions(store.state), useLayout(fake)).values()].flat()
    if (!order.length || !step) return
    event.preventDefault()
    const at = order.findIndex(({id}) => id === store.state.activeId)
    // A new chat has no tab: it counts as standing past the last one.
    const next = at < 0 ? (step > 0 ? 0 : order.length - 1) : (at + step + order.length) % order.length
    store.actions.select(order[next].id)
  }
  onMounted(() => document.addEventListener("keydown", onKeydown))
  onUnmounted(() => document.removeEventListener("keydown", onKeydown))
}
