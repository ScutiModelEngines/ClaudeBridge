import {onUnmounted, ref, type Ref} from "vue"
import type {Quota} from "../api/types"

export type QuotaWindow = Quota["windows"][number]
export type QuotaStatus = "counting" | "awaiting" | "unknown"

export interface QuotaCountdown {
  minutes: number
  percent: number | null
  status: QuotaStatus
  remaining: string
  resetAt: string
  resetsAt: number | null
}

export const resetSpan = (seconds: number): string => {
  const minutes = Math.max(1, Math.ceil(seconds / 60))
  const days = Math.floor(minutes / 1440)
  const hours = Math.floor(minutes / 60)
  return days > 0 ? `${days}d ${hours % 24}h` : hours > 0 ? `${hours}h ${minutes % 60}m` : `${minutes}m`
}

export const resetMoment = (seconds: number): string => new Date(seconds * 1000).toLocaleString(undefined,
  {weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit"})

/** Labels for one reported window. `resets_at` is Unix seconds; a missing time is unknown, and a past one awaits a fresh reading. */
export function quotaCountdown(window: QuotaWindow, nowMs: number): QuotaCountdown {
  const minutes = window.window_minutes
  const resetsAt = typeof window.resets_at === "number" && Number.isFinite(window.resets_at) && window.resets_at > 0 ? window.resets_at : null
  if (resetsAt === null) {
    return {minutes, percent: Math.round(window.used_percent), status: "unknown", remaining: "unknown", resetAt: "", resetsAt: null}
  }
  const resetAt = resetMoment(resetsAt)
  if (resetsAt - nowMs / 1000 <= 0) {
    return {minutes, percent: null, status: "awaiting", remaining: "awaiting refresh", resetAt, resetsAt}
  }
  return {minutes, percent: Math.round(window.used_percent), status: "counting", remaining: resetSpan(resetsAt - nowMs / 1000), resetAt, resetsAt}
}

const now = ref(Date.now())
let users = 0
let timer: ReturnType<typeof setInterval> | undefined

function tick() {
  now.value = Date.now()
}
function wake() {
  if (!document.hidden) tick()
}

/** One timer for every visible quota window, recomputed on wake and disposed with the last unmount. */
export function useQuotaClock(intervalMs = 30_000): {now: Readonly<Ref<number>>; tick: () => void} {
  users++
  if (users === 1) {
    timer = setInterval(tick, intervalMs)
    document.addEventListener("visibilitychange", wake)
    window.addEventListener("focus", wake)
    window.addEventListener("pageshow", wake)
  }
  tick()
  onUnmounted(() => {
    users--
    if (users > 0) return
    clearInterval(timer)
    timer = undefined
    document.removeEventListener("visibilitychange", wake)
    window.removeEventListener("focus", wake)
    window.removeEventListener("pageshow", wake)
  })
  return {now, tick}
}
