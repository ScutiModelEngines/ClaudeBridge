import {computed, inject, onUnmounted, ref, watch, type Ref} from "vue"
import type {Quota} from "../api/types"
import {quotaCountdown, useQuotaClock, type QuotaCountdown} from "../app/quota-clock"
import {TransportKey, type SessionState} from "../store/types"

/** The one-line reading under a quota ring: percent, time left and the local reset date and time. */
export function quotaLine(count: QuotaCountdown): string {
  if (count.status === "awaiting") return `reset · awaiting refresh${count.resetAt ? ` · ${count.resetAt}` : ""}`
  if (count.status === "unknown") return `${count.percent}% used · reset time unknown`
  return `${count.percent}% used · resets in ${count.remaining} · ${count.resetAt}`
}

export function useQuota(session: Ref<SessionState | undefined>, id: Ref<string | null>) {
  const transport = inject(TransportKey)!
  const clock = useQuotaClock()
  const windows = ref<Quota["windows"]>([])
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
  // GET /quota only reads the numbers the bridge already holds; it never calls the model.
  const timer = setInterval(() => {
    if (codex.value) void refresh()
  }, 60000)
  onUnmounted(() => clearInterval(timer))

  function reading(minutes: number, name: string) {
    const window = codex.value ? windows.value.find((each) => each.window_minutes === minutes) : undefined
    if (!window) return null
    const count = quotaCountdown(window, clock.now.value)
    const suffix = count.status === "counting" ? ` · ${count.remaining}` : count.status === "awaiting" ? " · awaiting refresh" : ""
    return {percent: count.percent, description: `${name} limit · ${quotaLine(count)}`, suffix}
  }
  return {reading}
}
