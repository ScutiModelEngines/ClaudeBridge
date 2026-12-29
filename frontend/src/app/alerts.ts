import {onUnmounted, watch} from "vue"
import type {SessionRow} from "../api/types"
import {attention, unread} from "../shell/attention"
import type {Store} from "../store/types"
import {toast} from "../ui/toasts"
import {alertSettings, type AlertKind} from "./alert-settings"

const running = ["requesting", "streaming", "waiting_permission"]
const bodies: Record<AlertKind, string> = {permission: "Needs your approval", question: "Has a question for you", done: "Finished"}

// The browser's Notification object may be missing or replaced by tests.
type Note = {close(): void; addEventListener(type: string, listener: () => void): void}
type Notifier = {permission: NotificationPermission; requestPermission(): Promise<NotificationPermission>; new (title: string, options: {body: string; tag: string}): Note}

function notifier(): Notifier | undefined {
  return (globalThis as {Notification?: Notifier}).Notification
}

/** Asked only from the settings button, never on the first click of the page. */
export function requestNotificationPermission(): Promise<NotificationPermission> | undefined {
  return notifier()?.requestPermission()
}

export function useAlerts(store: Store, fake: boolean) {
  const settings = alertSettings().state
  const lastState = new Map<string, string>()
  // The last alert raised per chat, so a replayed stream event (after a reconnect) never raises it again.
  const announced = new Map<string, string>()
  const pageTitle = document.title
  let warnedBlocked = false
  let audio: AudioContext | undefined

  function beep() {
    try {
      audio ??= new AudioContext()
      const tone = audio.createOscillator()
      const gain = audio.createGain()
      tone.frequency.value = 880
      gain.gain.value = 0.08
      tone.connect(gain).connect(audio.destination)
      tone.start()
      tone.stop(audio.currentTime + 0.18)
    } catch { /* no audio */ }
  }

  function clearTitle() {
    if (!document.hasFocus()) return
    document.title = pageTitle
    window.removeEventListener("focus", clearTitle)
  }
  function markTitle(text: string) {
    document.title = "● " + text
    window.addEventListener("focus", clearTitle)
  }

  // The end of a turn is named by the moment it finished, so the same finish seen twice keeps its key.
  function finishedKey(id: string): string {
    const state = store.state.byId[id]
    const finished = state?.usage?.finished_at
    if (typeof finished === "number") return "done:" + finished
    const messages = state?.messages ?? []
    for (let index = messages.length - 1; index >= 0; index--) {
      const at = messages[index]?.done?.finished_at
      if (typeof at === "number") return "done:" + at
    }
    return "done:" + (messages[messages.length - 1]?.message_id ?? sessionActivity(id))
  }

  function sessionActivity(id: string) {
    return store.state.sessions.find(row => row.id === id)?.last_activity ?? Date.now()
  }

  function kindOf(session: SessionRow, now: string, before: string): {kind: AlertKind; key: string} | null {
    if (now === "waiting_permission") {
      const kind = attention(session, store.state)
      if (kind !== "permission" && kind !== "question") return null
      return {kind, key: kind + ":" + (store.state.byId[session.id]?.pendingPermission?.request_id ?? "")}
    }
    if (now === "idle" && running.includes(before)) return {kind: "done", key: finishedKey(session.id)}
    return null
  }

  // A disabled or muted alert still leaves its dot and unread mark in the app; it only skips the notification and fallback.
  function announce(session: SessionRow, now: string, before: string) {
    const found = kindOf(session, now, before)
    if (!found || announced.get(session.id) === found.key) return
    announced.set(session.id, found.key)
    if (fake || !settings[found.kind] || settings.muted[session.id]) return
    if (session.id === store.state.activeId && document.hasFocus() && !document.hidden) return
    const title = store.state.byId[session.id]?.meta.title ?? session.title ?? "ClaudeBridge"
    const body = bodies[found.kind]
    const Note = notifier()
    if (!Note || Note.permission !== "granted") {
      // No desktop notification allowed: a beep and the tab title still tell you.
      beep()
      markTitle(body + " · " + title)
      // Over plain HTTP the browser has no setting that allows them.
      if (!warnedBlocked && globalThis.isSecureContext && Note) {
        warnedBlocked = true
        toast("warning", "Desktop notifications are off for this page. Allow them in the browser's site settings.")
      }
      return
    }
    let note: Note
    try {
      note = new Note(title, {body, tag: session.id + ":" + found.kind})
    } catch {
      beep()
      markTitle(body + " · " + title)
      return
    }
    note.addEventListener("click", () => {
      window.focus()
      store.actions.select(session.id)
      note.close()
    })
  }

  function trackFinished() {
    for (const session of store.state.sessions) {
      const {id} = session
      const now = session.state === "idle" && session.background_tasks ? "background" : session.state ?? ""
      const before = lastState.get(id)
      if (id === store.state.activeId || now === "background") unread.delete(id)
      else if (now === "idle" && running.includes(before ?? "")) unread.add(id)
      // The open chat's stream is not live while it connects or reconnects: no alert is read until it is back,
      // and the replayed stream only raises a finish whose key (its finish time) was not announced before.
      const connection = store.state.byId[id]?.connection
      if (id === store.state.activeId && connection && connection !== "open") continue
      if (before !== undefined) announce(session, now, before)
      lastState.set(id, now)
    }
  }
  watch(() => JSON.stringify([store.state.activeId, store.state.sessions.map((session) => [session.id, session.state,
    session.background_tasks, store.state.byId[session.id]?.pendingPermission?.request_id,
    store.state.byId[session.id]?.connection === "open"])]), trackFinished, {immediate: true})

  onUnmounted(() => {
    window.removeEventListener("focus", clearTitle)
  })
  // Signing out clears what the signed-in page was showing: pending alerts, baselines and the tab title.
  function clear() {
    lastState.clear()
    announced.clear()
    clearTitle()
  }
  active = {clear}
  return {clear}
}

/** The alerts of App.vue, so signing out can end them with the signed-in page. */
let active: {clear(): void} | undefined

export function clearAlertsOnSignOut(): void {
  active?.clear()
}
