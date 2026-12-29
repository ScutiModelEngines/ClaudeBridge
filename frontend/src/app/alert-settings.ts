import {reactive} from "vue"

const LOOPBACK = new Set(["localhost", "127.0.0.1", "::1"])

function bare(hostname: string | undefined): string {
  return (hostname ?? "").replace(/^\[|\]$/g, "")
}

/** LocalStorage only when the page is served from this computer; a shared server keeps preferences in memory. */
export function settingsScope(location: Pick<Location, "hostname"> | undefined = globalThis.location): "device" | "memory" {
  return location && LOOPBACK.has(bare(location.hostname)) ? "device" : "memory"
}

export type AlertKind = "permission" | "question" | "done"

export interface AlertSettings {
  permission: boolean
  question: boolean
  done: boolean
  muted: Record<string, boolean>
}

export interface QuotaSettings {
  visible: boolean
}

export const DEFAULT_ALERTS: AlertSettings = {permission: true, question: true, done: true, muted: {}}
export const DEFAULT_QUOTA: QuotaSettings = {visible: true}

export interface SettingsStorage {
  state: Readonly<AlertSettings & QuotaSettings>
  scope: "device" | "memory"
  snapshot(): AlertSettings
  saveAlerts(value: AlertSettings): boolean
  saveQuota(value: QuotaSettings): boolean
  reset(): void
}

const keys = (scope: string) => ({
  alerts: `ccb.settings-alerts.v1.${scope}`,
  quota: `ccb.settings-quota.v1.${scope}`,
})

function readJson<T extends object>(key: string, fallback: T): T {
  try {
    const raw = localStorage.getItem(key)
    if (raw === null) return fallback
    const parsed = JSON.parse(raw) as unknown
    return parsed && typeof parsed === "object" && !Array.isArray(parsed) ? parsed as T : fallback
  } catch { return fallback }
}

function writeJson(key: string, value: unknown): boolean {
  try { localStorage.setItem(key, JSON.stringify(value)); return true } catch { return false }
}

/** Shared preference adapter for alerts and quota. Localhost keeps them on this device; elsewhere they live in memory. */
export function createSettingsStorage(scope: "device" | "memory" = settingsScope()): SettingsStorage {
  const names = keys(scope)
  const stored = scope === "device" ? readJson<Partial<AlertSettings>>(names.alerts, {}) : {}
  const muted = stored.muted && typeof stored.muted === "object" && !Array.isArray(stored.muted) ? stored.muted : {}
  const quota = scope === "device" ? readJson<Partial<QuotaSettings>>(names.quota, {}) : {}
  const state = reactive<AlertSettings & QuotaSettings>({
    permission: typeof stored.permission === "boolean" ? stored.permission : DEFAULT_ALERTS.permission,
    question: typeof stored.question === "boolean" ? stored.question : DEFAULT_ALERTS.question,
    done: typeof stored.done === "boolean" ? stored.done : DEFAULT_ALERTS.done,
    muted: {...muted},
    visible: typeof quota.visible === "boolean" ? quota.visible : DEFAULT_QUOTA.visible,
  })
  const writes = scope === "device"
  function snapshot(): AlertSettings {
    return {permission: state.permission, question: state.question, done: state.done, muted: {...state.muted}}
  }
  function saveAlerts(value: AlertSettings): boolean {
    const ok = !writes || writeJson(names.alerts, value)
    Object.assign(state, value, {muted: {...value.muted}})
    return ok
  }
  function saveQuota(value: QuotaSettings): boolean {
    state.visible = value.visible
    return !writes || writeJson(names.quota, value)
  }
  function reset() {
    Object.assign(state, DEFAULT_ALERTS, DEFAULT_QUOTA, {muted: {}})
    if (!writes) return
    try {
      localStorage.removeItem(names.alerts)
      localStorage.removeItem(names.quota)
    } catch { /* nothing stored */ }
  }
  return {state, scope, snapshot, saveAlerts, saveQuota, reset}
}

let shared: SettingsStorage | undefined

/** The app-wide store of alert and quota preferences. */
export function alertSettings(): SettingsStorage {
  shared ??= createSettingsStorage()
  return shared
}

/** Forget the shared store (tests and sign-out). */
export function resetSettingsStorage() {
  shared = undefined
}

/** Signing out ends a shared server's session: its in-memory preferences go; saved device choices stay. */
export function clearAlertSettingsMemory(): void {
  if (shared?.scope !== "memory") return
  shared.reset()
}
