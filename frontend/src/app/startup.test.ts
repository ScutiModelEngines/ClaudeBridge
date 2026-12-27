import {mount} from "@vue/test-utils"
import {afterEach, beforeEach, expect, test, vi} from "vitest"
import {defineComponent} from "vue"
import type {SessionRow, Transport} from "../api/types"
import {createStore} from "../store/store"
import {useStartup} from "./startup"

beforeEach(() => { vi.useFakeTimers() })
afterEach(() => { vi.useRealTimers() })

const row = (id: string) => ({id, title: id, state: "streaming"}) as SessionRow

async function open(...ids: string[]) {
  const listSessions = vi.fn(async () => ids.map(row))
  const transport = {openEvents: () => () => {}, listSessions, listProviders: async () => [], getSettings: async () => ({})} as unknown as Transport
  const store = createStore(transport)
  let load = async () => {}
  const page = mount(defineComponent({setup() { ({load} = useStartup(store, transport, true)); return () => null }}))
  await load()
  store.actions.select("a")
  const shown = () => store.state.sessions.map(({id}) => id).sort()
  const poll = (...now: string[]) => { listSessions.mockResolvedValue(now.map(row)); return vi.advanceTimersByTimeAsync(3000) }
  return {store, page, shown, poll, listSessions}
}

test("A chat closed elsewhere leaves the page, the open one stays until another is chosen", async () => {
  const {store, page, shown, poll} = await open("a", "b", "c")
  await poll("a", "c")
  expect(shown()).toEqual(["a", "c"])
  await poll("c")
  expect(shown()).toEqual(["a", "c"])
  store.actions.select("c")
  await poll("c")
  expect(shown()).toEqual(["c"])
  page.unmount()
})

test("A new chat appears when only one was left", async () => {
  const {page, shown, poll} = await open("a")
  await poll("a", "d")
  expect(shown()).toEqual(["a", "d"])
  page.unmount()
})

test("A failed list or a chat created during the check removes nothing", async () => {
  const {store, page, shown, listSessions} = await open("a", "b")
  listSessions.mockRejectedValueOnce(new Error("offline"))
  await vi.advanceTimersByTimeAsync(3000)
  expect(shown()).toEqual(["a", "b"])
  listSessions.mockImplementationOnce(async () => {
    store.dispatch({type: "ui:session", session: row("new")})
    return [row("a"), row("b")]
  })
  await vi.advanceTimersByTimeAsync(3000)
  expect(shown()).toEqual(["a", "b", "new"])
  page.unmount()
})
