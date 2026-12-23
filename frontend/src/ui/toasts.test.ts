import {afterEach, beforeEach, expect, test, vi} from "vitest"
import {clearNotifications, closeToast, holdToasts, readNotifications, toast, toastState, touchToast} from "./toasts"

const live = () => toastState.toasts.map(({text}) => text)
const kept = () => toastState.notifications.map(({text}) => text)

beforeEach(() => { vi.useFakeTimers() })
afterEach(() => {
  holdToasts(false)
  for (const {id} of [...toastState.toasts]) closeToast(id)
  clearNotifications()
  vi.useRealTimers()
})

test("a toast stacks after 2 seconds, expires after 5 and becomes a notification", () => {
  toast("error", "a")
  vi.advanceTimersByTime(1999)
  expect(toastState.toasts[0].stacked).toBe(false)
  vi.advanceTimersByTime(1)
  expect(toastState.toasts[0].stacked).toBe(true)
  vi.advanceTimersByTime(2999)
  expect(live()).toEqual(["a"])
  vi.advanceTimersByTime(1)
  expect([live(), kept(), toastState.unread]).toEqual([[], ["a"], 1])
})

test("the time stands still while the toasts are held", () => {
  toast("error", "a")
  vi.advanceTimersByTime(4000)
  holdToasts(true)
  toast("error", "b")
  vi.advanceTimersByTime(60000)
  expect(live()).toEqual(["a", "b"])
  holdToasts(false)
  vi.advanceTimersByTime(1000)
  expect(live()).toEqual(["b"])
  vi.advanceTimersByTime(4000)
  expect(live()).toEqual([])
})

test("the sixth toast ends the oldest one", () => {
  for (const text of ["1", "2", "3", "4", "5", "6"]) toast("warning", text)
  expect([live(), kept()]).toEqual([["2", "3", "4", "5", "6"], ["1"]])
})

test("a touched toast is not kept, and its close is reported", () => {
  const onClose = vi.fn()
  toast("error", "a", {onClose})
  touchToast(toastState.toasts[0].id)
  vi.advanceTimersByTime(5000)
  expect([live(), kept(), onClose.mock.calls.length]).toEqual([[], [], 1])
})

test("opening the list clears the badge, and what arrives meanwhile is read", () => {
  toast("error", "a")
  vi.advanceTimersByTime(5000)
  readNotifications(true)
  toast("error", "b")
  vi.advanceTimersByTime(5000)
  readNotifications(false)
  expect([toastState.unread, kept()]).toEqual([0, ["b", "a"]])
})
