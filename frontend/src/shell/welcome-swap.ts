import {computed, inject, nextTick, ref, watch, type Ref} from "vue"
import {StoreKey, type Store} from "../store/types"
import {useSidePanel} from "./panel-state"

// Resolves when the side panel (or its narrow sheet) has finished sliding away.
async function collapsed() {
  await nextTick()
  await nextTick() // the sheet closes one tick after its state changes
  const moving = document.querySelectorAll(".workspace, #side-panel, #environment-sheet")
  await Promise.allSettled([...moving].flatMap((element) => element.getAnimations?.() ?? []).map((animation) => animation.finished))
}

// Whether the welcome screen replaces the workspace. `hold` keeps it up while a session opens from its card.
export function useWelcomeSwap(loading: Ref<boolean>, error: Ref<string>) {
  const store = inject(StoreKey) as Store
  const shown = ref(false)
  const hold = ref(false)
  const panel = useSidePanel()
  let first = true
  let collapsing = false
  const empty = computed(() => !loading.value && !store.state.sessions.length && !error.value)
  async function sync() {
    if (hold.value || collapsing) return
    // The first paint is the only swap without the effect; once sessions have loaded, a no-change sync ends it.
    if (empty.value === shown.value) {
      if (!loading.value) first = false
      return
    }
    if (empty.value && panel.visible.value) {
      panel.show(false)
      if (!document.hidden && !first) {
        collapsing = true
        await collapsed()
        collapsing = false
        return sync() // a session may have opened meanwhile
      }
    }
    const next = empty.value
    const swap = () => { shown.value = next; return nextTick() }
    if (document.startViewTransition && !document.hidden && !first) {
      document.documentElement.classList.add("vt")
      document.startViewTransition(swap).finished.finally(() => document.documentElement.classList.remove("vt"))
    } else swap()
    first = false
  }
  watch([empty, loading, hold], sync, {immediate: true})
  return {shown, hold}
}
