import {computed, inject, onUnmounted, ref, watch, type Ref} from "vue"
import type {Quota} from "../api/types"
import {TransportKey, type SessionState} from "../store/types"

const resetSpan = (seconds: number) => {
  const minutes = Math.ceil(seconds / 60)
  const days = Math.floor(minutes / 1440)
  const hours = Math.floor(minutes / 60)
  return days > 0 ? `${days}d ${hours % 24}h` : hours > 0 ? `${hours}h ${minutes % 60}m` : `${minutes}m`
}

// Plan limits of the Codex login; other providers have none.
export function useQuota(session: Ref<SessionState | undefined>, id: Ref<string | null>) {
  const transport = inject(TransportKey)!
  const windows = ref<Quota["windows"]>([])
  const now = ref(Date.now())
  const codex = computed(() => session.value?.meta.provider === "codex")

  async function refresh() {
    try {
      const data = await transport.getQuota()
      if (Array.isArray(data?.windows)) {
        windows.value = data.windows.filter((window) => typeof window?.used_percent === "number"
          && typeof window.window_minutes === "number"
          && (window.resets_at === null || typeof window.resets_at === "number"))
      }
    } catch { /* keep the last reading */ }
  }
  watch(() => codex.value ? `${id.value}:${session.value?.usage.finished_at ?? ""}` : "", (key) => {
    if (key) void refresh()
  }, {immediate: true})
  const timer = setInterval(() => {
    now.value = Date.now()
    if (codex.value) void refresh()
  }, 60000)
  onUnmounted(() => clearInterval(timer))

  function reading(minutes: number, name: string) {
    const window = codex.value ? windows.value.find((each) => each.window_minutes === minutes) : undefined
    if (!window) return null
    const left = window.resets_at == null ? null : window.resets_at - now.value / 1000
    const expired = left !== null && left <= 0
    const percent = expired ? null : Math.round(window.used_percent)
    const reset = expired ? "reset" : left === null ? "" : resetSpan(left)
    const text = expired ? "reset · no new reading" : `${percent}% used${reset ? ` · resets in ${reset}` : ""}`
    return {percent, description: `${name} limit · ${text}`, suffix: reset ? ` · ${reset}` : ""}
  }
  return {reading}
}
