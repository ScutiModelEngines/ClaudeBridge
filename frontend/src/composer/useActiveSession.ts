import {computed, inject} from "vue"
import {canSend} from "../store/store"
import {StoreKey} from "../store/types"

export function useActiveSession() {
  const store = inject(StoreKey)!
  const activeId = computed(() => store.state.activeId)
  const session = computed(() => activeId.value === null ? undefined : store.state.byId[activeId.value])
  const busy = computed(() => ["requesting", "streaming"].includes(session.value?.status ?? ""))
  const waiting = computed(() => session.value?.status === "waiting_permission" || Boolean(session.value?.pendingPermission))
  const ready = computed(() => canSend(session.value?.status ?? ""))
  return {store, activeId, session, busy, waiting, ready}
}
