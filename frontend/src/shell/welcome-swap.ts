import {computed, inject, nextTick, ref, watch, type Ref} from "vue"
import {StoreKey, type Store} from "../store/types"

// Whether the welcome screen replaces the workspace. `hold` keeps it up while a session opens from its card.
export function useWelcomeSwap(loading: Ref<boolean>, error: Ref<string>) {
  const store = inject(StoreKey) as Store
  const shown = ref(false)
  const hold = ref(false)
  let first = true
  const empty = computed(() => !loading.value && !store.state.sessions.length && !error.value)
  watch([empty, loading, hold], () => {
    if (hold.value) return
    // The first paint is the only swap without the effect; once sessions have loaded, a no-change sync ends it.
    if (empty.value === shown.value) {
      if (!loading.value) first = false
      return
    }
    const next = empty.value
    const swap = () => { shown.value = next; return nextTick() }
    if (document.startViewTransition && !document.hidden && !first) {
      document.documentElement.classList.add("vt")
      document.startViewTransition(swap).finished.finally(() => document.documentElement.classList.remove("vt"))
    } else swap()
    first = false
  }, {immediate: true})
  return {shown, hold}
}
