import {reactive, readonly} from "vue"

export type ToastKind = "error" | "warning"
export interface Notification {
  readonly id: number
  readonly kind: ToastKind
  readonly text: string
  readonly detail: string
  readonly at: number
}
export interface Toast extends Notification {
  stacked: boolean // old enough to lie in the pile
  touched: boolean // the user has dealt with it, so it is not kept as a notification
}

export const TOAST_LIFE = 5000
export const TOAST_SETTLE = 2000
export const TOAST_LIMIT = 5
const KEPT = 50

interface Timer { left: number; since: number; expiry?: ReturnType<typeof setTimeout>; settle: ReturnType<typeof setTimeout>; onClose?: () => void }

const state = reactive({
  toasts: [] as Toast[], // oldest first
  notifications: [] as Notification[], // newest first
  unread: 0,
  arrivals: 0, // each notification shakes the bell once
  reading: false, // the notification list is open
})
const timers = new Map<number, Timer>()
let held = false
let lastId = 0

function run(id: number, timer: Timer) {
  timer.since = Date.now()
  timer.expiry = setTimeout(() => closeToast(id), timer.left)
}

export function toast(kind: ToastKind, text: string, {detail = "", onClose}: {detail?: string; onClose?: () => void} = {}) {
  const id = ++lastId
  state.toasts.push({id, kind, text, detail, at: Date.now(), stacked: false, touched: false})
  const timer: Timer = {left: TOAST_LIFE, since: 0, onClose, settle: setTimeout(() => {
    const entry = state.toasts.find((each) => each.id === id)
    if (entry) entry.stacked = true
  }, TOAST_SETTLE)}
  timers.set(id, timer)
  if (!held) run(id, timer)
  if (state.toasts.length > TOAST_LIMIT) closeToast(state.toasts[0].id)
}

export const toastError = (failure: unknown) => toast("error", failure instanceof Error ? failure.message : String(failure))

export function touchToast(id: number) {
  const entry = state.toasts.find((each) => each.id === id)
  if (entry) entry.touched = true
}

// A toast nobody touched moves to the notifications.
export function closeToast(id: number) {
  const index = state.toasts.findIndex((each) => each.id === id)
  if (index < 0) return
  const [{stacked: _, touched, ...entry}] = state.toasts.splice(index, 1)
  const timer = timers.get(id)
  timers.delete(id)
  clearTimeout(timer?.expiry)
  clearTimeout(timer?.settle)
  if (!touched) {
    state.notifications.unshift(entry)
    state.notifications.length = Math.min(state.notifications.length, KEPT)
    if (!state.reading) state.unread++
    state.arrivals++
  }
  timer?.onClose?.()
}

// While the pointer or the keyboard focus is on the toasts, their time stands still.
export function holdToasts(on: boolean) {
  if (on === held) return
  held = on
  for (const [id, timer] of timers) {
    if (!on) run(id, timer)
    else {
      clearTimeout(timer.expiry)
      timer.left -= Date.now() - timer.since
    }
  }
}

export function readNotifications(open: boolean) {
  state.reading = open
  if (open) state.unread = 0
}
export function clearNotifications() {
  state.notifications = []
  state.unread = 0
}

export const toastState = readonly(state)
