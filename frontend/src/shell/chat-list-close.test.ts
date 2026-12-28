import {flushPromises, mount} from "@vue/test-utils"
import {reactive} from "vue"
import {expect, it, vi} from "vitest"
import {StoreKey, type Store} from "../store/types"
import {useDialogs, type ConfirmOptions} from "../ui/dialogs"
import ChatList from "./ChatList.vue"

const {remove} = vi.hoisted(() => ({remove: vi.fn()}))
vi.mock("../thread/saved-chats", async () => {
  const {ref} = await import("vue")
  const rows = ref([{id: "old", cwd: "D:\\App", title: "old", provider: "claude", model: "sonnet", modified: 1}])
  return {useSavedChats: () => ({rows, failed: ref(false), opening: ref(), load: vi.fn(), resume: vi.fn(), remove})}
})

it("closes only the open chats of a mixed selection", async () => {
  const session = (id: string) => ({id, cwd: "D:\\App", title: id, provider: "codex", state: "idle"})
  const state = reactive({sessions: [session("a"), session("b"), session("c")], byId: {}, activeId: "c", providers: []})
  const closeSession = vi.fn(async (id: string) => { state.sessions = state.sessions.filter((row) => row.id !== id) })
  const list = mount(ChatList, {props: {query: ""}, global: {provide: {[StoreKey as symbol]: {state, actions: {closeSession}} as unknown as Store}}})
  for (const id of ["a", "b", "old"]) await list.get(`[data-chat="${id}"]`).trigger("click", {ctrlKey: true})

  void list.vm.closePicked()
  const {state: dialogs, resolveConfirm} = useDialogs()
  const options = dialogs.confirm!.payload as ConfirmOptions
  expect(options.title).toBe("Close 2 chats?")
  await options.run()
  resolveConfirm(true)
  await flushPromises()

  expect(closeSession.mock.calls).toEqual([["a"], ["b"]])
  expect(remove).not.toHaveBeenCalled()
  expect([...list.vm.picked]).toEqual(["old"])
})
