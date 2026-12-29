import {createApp, nextTick, reactive} from "vue"
import {expect, test, vi} from "vitest"
import type {Store} from "../store/types"
import {alertSettings, resetSettingsStorage, settingsScope} from "./alert-settings"
import {useAlerts} from "./alerts"
import {unread} from "../shell/attention"

test("chooses the storage scope without shadowing the browser location", () => {
  expect(settingsScope()).toBe(settingsScope(window.location))
  expect(settingsScope({hostname: "bridge.local"})).toBe("memory")
})

test("mute preserves unread state and reconnect does not repeat completion", async () => {
  const notify = vi.fn()
  vi.stubGlobal("Notification", class {
    static permission = "granted"
    constructor() { notify() }
    addEventListener() {}
  })
  const row = reactive({id: "a", state: "streaming"})
  const chat = reactive({meta: {}, usage: {finished_at: 1}})
  const store = {state: {sessions: [row], byId: {a: chat}}} as unknown as Store
  const prefs = alertSettings()
  prefs.saveAlerts({...prefs.snapshot(), muted: {a: true}})
  const app = createApp({setup() { useAlerts(store, false); return () => null }})
  app.mount(document.createElement("div"))
  try {
    row.state = "idle"
    await nextTick()
    expect(unread.has("a")).toBe(true)
    expect(notify).not.toHaveBeenCalled()
    prefs.saveAlerts({...prefs.snapshot(), muted: {}})
    for (const finished of [1, 2, 2]) {
      row.state = "streaming"
      await nextTick()
      chat.usage.finished_at = finished
      row.state = "idle"
      await nextTick()
    }
    expect(notify).toHaveBeenCalledTimes(1)
  } finally {
    app.unmount()
    unread.delete("a")
    resetSettingsStorage()
    vi.unstubAllGlobals()
  }
})
