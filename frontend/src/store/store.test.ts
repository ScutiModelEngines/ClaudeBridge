import {expect, test, vi} from "vitest"
import type {ProviderRow, SessionRow, Transport} from "../api/types"
import {createStore} from "./store"

function setup(overrides: Partial<Transport> = {}) {
  const transport = {openEvents: () => () => {}, patchSession: async () => ({}), ...overrides} as unknown as Transport
  const store = createStore(transport)
  store.dispatch({type: "ui:session", session: {id: "a", title: "Named", state: "idle"} as SessionRow})
  store.actions.select("a")
  let seq = 0
  const emit = (type: string, data: Record<string, unknown> = {}) => store.dispatch({type, session_id: "a", seq: ++seq, ...data})
  return {store, emit, session: store.state.byId.a}
}

test("Lines of one assistant message add up and replace the streamed text", () => {
  const {emit, session} = setup()
  emit("text_delta", {message_id: "m", block: 0, text: "Hel"})
  emit("text_delta", {message_id: "m", block: 0, text: "lo"})
  expect(session.messages[0]).toMatchObject({partial: true, blocks: [{type: "text", text: "Hello"}]})
  emit("message", {message_id: "m", role: "assistant", blocks: [{type: "text", text: "Hello there"}]})
  emit("message", {message_id: "m", role: "assistant", blocks: [{type: "tool_use", id: "t", name: "Read"}]})
  expect(session.messages).toHaveLength(1)
  expect(session.messages[0].blocks).toMatchObject([{text: "Hello there"}, {id: "t"}])
})

test("A replayed event is ignored", () => {
  const {store, session} = setup()
  const event = {type: "text_delta", session_id: "a", seq: 1, message_id: "m", block: 0, text: "x"}
  store.dispatch(event)
  store.dispatch(event)
  expect(session.messages[0].blocks?.[0].text).toBe("x")
})

test("The streamed user message replaces its local copy, and a failed send removes it", async () => {
  const sendMessage = vi.fn().mockResolvedValueOnce(undefined).mockRejectedValueOnce(new Error("offline"))
  const {store, emit, session} = setup({sendMessage})
  await store.actions.send("first")
  expect(session.messages[0].local).toBe(true)
  emit("message", {message_id: "u1", role: "user", blocks: [{type: "text", text: "first"}]})
  expect(session.messages.map(({message_id}) => message_id)).toEqual(["u1"])
  await expect(store.actions.send("second")).rejects.toThrow("offline")
  expect(session.messages).toHaveLength(1)
})

test("Permission requests queue, and a failed answer brings the request back", async () => {
  const answerPermission = vi.fn().mockRejectedValueOnce(new Error("offline")).mockResolvedValue(undefined)
  const {store, emit, session} = setup({answerPermission})
  emit("status", {state: "waiting_permission"})
  emit("permission_request", {request_id: "p1", name: "Bash"})
  emit("permission_request", {request_id: "p2", name: "Edit"})
  expect(session.pendingPermission?.request_id).toBe("p1")

  const failed = store.actions.answerPermission("p1", "allow")
  expect(session.pendingPermission?.request_id).toBe("p2")
  await expect(failed).rejects.toThrow("offline")
  expect(session.pendingPermission?.request_id).toBe("p1")
  expect(session.permissionQueue).toHaveLength(2)
  expect(session.permissionResult).toBe(null)

  await store.actions.answerPermission("p1", "allow")
  await store.actions.answerPermission("p2", "deny")
  expect(session.pendingPermission).toBe(null)
  expect(session.status).toBe("streaming")
})

test("A reload refreshes the shared provider list without restoring a stale result", async () => {
  const requests: ((rows: ProviderRow[]) => void)[] = []
  const {store} = setup({listProviders: () => new Promise((resolve) => requests.push(resolve))})
  const oldLoad = store.actions.loadProviders()
  const reload = store.actions.loadProviders({refresh: true})
  const providers = [{id: "freemodels", unavailable_models: ["freemodels-heavy"]}] as ProviderRow[]
  requests[1](providers)
  expect(await reload).toEqual(providers)
  requests[0]([{id: "freemodels", unavailable_models: []}] as unknown as ProviderRow[])
  expect(await oldLoad).toEqual(providers)
  expect(store.state.providers).toEqual(providers)
})

test("A saved conversation counts as loading until its history arrives, once", () => {
  vi.useFakeTimers()
  try {
    const {store} = setup()
    const add = (id: string, saved: string | null) =>
      store.dispatch({type: "ui:session", session: {id, title: id, state: "idle", claude_session_id: saved} as SessionRow})
    add("new", null)
    store.actions.select("new")
    expect(store.state.byId.new.loading).toBe(false)
    add("saved", "c1")
    store.actions.select("saved")
    expect(store.state.byId.saved.loading).toBe(true)
    store.dispatch({type: "status", session_id: "saved", seq: 1, state: "idle"})
    expect(store.state.byId.saved.loading).toBe("arriving")
    vi.advanceTimersByTime(300)
    expect(store.state.byId.saved.loading).toBe(false)
    store.actions.select("new")
    store.actions.select("saved")
    expect(store.state.byId.saved.loading).toBe(false)
    add("silent", "c2")
    store.actions.select("silent")
    vi.advanceTimersByTime(15000)
    expect(store.state.byId.silent.loading).toBe(false)
  } finally { vi.useRealTimers() }
})
