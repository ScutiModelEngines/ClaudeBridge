import {onUnmounted, watch} from "vue"
import type {SessionRow} from "../api/types"
import {taskNote} from "../dialogs/session/task-note"
import {attention, unread} from "../shell/attention"
import type {Store} from "../store/types"

const running = ["requesting", "streaming", "waiting_permission"]
const bodies = {permission: "Needs your approval", question: "Has a question for you", done: "Finished"} as const

// Desktop notifications for an approval, a question and a finished run, when the user is not looking at that session.
export function useAlerts(store: Store, fake: boolean) {
  const lastState = new Map<string, string>()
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

  function announce(session: SessionRow, now: string, before: string) {
    let kind: keyof typeof bodies | "" = ""
    let key = ""
    if (now === "waiting_permission") {
      kind = attention(session, store.state)
      key = kind + ":" + (store.state.byId[session.id]?.pendingPermission?.request_id ?? "")
    } else if (now === "idle" && running.includes(before)) {
      kind = "done"
      key = "done:" + Date.now()
    }
    if (!kind || announced.get(session.id) === key) return
    announced.set(session.id, key)
    if (fake) return
    if (session.id === store.state.activeId && document.hasFocus() && !document.hidden) return
    const title = store.state.byId[session.id]?.meta.title ?? session.title ?? "ClaudeBridge"
    const body = bodies[kind]
    if (!("Notification" in window) || Notification.permission !== "granted") {
      // No desktop notification allowed: a beep and the tab title still tell you.
      beep()
      markTitle(body + " · " + title)
      if (!warnedBlocked && "Notification" in window) {
        warnedBlocked = true
        taskNote("Desktop notifications are off for this page. Allow them in the browser's site settings.")
      }
      return
    }
    const note = new Notification(title, {body, tag: session.id + ":" + kind})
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
      if (before !== undefined) announce(session, now, before)
      lastState.set(id, now)
    }
  }
  watch(() => JSON.stringify([store.state.activeId, store.state.sessions.map((session) => [session.id, session.state,
    session.background_tasks, store.state.byId[session.id]?.pendingPermission?.request_id])]), trackFinished, {immediate: true})

  // Browsers only allow the permission prompt after a click or key press.
  const ask = () => { void Notification.requestPermission() }
  if ("Notification" in window && Notification.permission === "default" && !fake) {
    document.addEventListener("pointerdown", ask, {once: true})
    document.addEventListener("keydown", ask, {once: true})
  }
  onUnmounted(() => {
    document.removeEventListener("pointerdown", ask)
    document.removeEventListener("keydown", ask)
    window.removeEventListener("focus", clearTitle)
  })
}
