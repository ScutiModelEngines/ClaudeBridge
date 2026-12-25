// @vitest-environment jsdom
import {flushPromises, mount} from "@vue/test-utils"
import {reactive} from "vue"
import {expect, test, vi} from "vitest"
import {StoreKey, TransportKey} from "../store/types"
import {useDialogs} from "../ui/dialogs"
import FolderMenu from "./FolderMenu.vue"

const menuStub = {template: "<div><slot /></div>", emits: ["toggle"], methods: {open() {}, close() {}, focusFirst() {}}}

function footer(claude: string | null) {
  const meta = {id: "a", cwd: "D:\\Work", claude_session_id: claude}
  const setUpSandbox = vi.fn(async () => ({claude: "1"}))
  const setFolder = vi.fn(async () => {})
  const store = {state: reactive({activeId: "a", byId: {a: {meta, status: "idle"}}}), actions: {setFolder}, subscribe: () => () => {}}
  const api = {listSandboxes: async () => ({host: "s", port: 1, sandboxes: ["projects"], detected: ["projects"], key: "k"}), setUpSandbox, pickFolder: async () => ({path: "D:\\Other"})}
  const wrapper = mount(FolderMenu, {props: {disabled: false},
    global: {stubs: {teleport: true, MenuPopover: menuStub}, provide: {[StoreKey as symbol]: store, [TransportKey as symbol]: api}}})
  wrapper.getComponent(menuStub).vm.$emit("toggle", true)
  const press = async (text: string) => {
    await flushPromises()
    await wrapper.findAll("button").find((each) => each.text() === text)!.trigger("click")
    await flushPromises()
  }
  return {press, setFolder, setUpSandbox}
}

test("A chat that has not begun moves to a sandbox or to a folder of this computer", async () => {
  const {press, setFolder, setUpSandbox} = footer(null)
  await press("projects")
  expect(setFolder).toHaveBeenLastCalledWith("forge://projects/workspace")
  expect(setUpSandbox).toHaveBeenCalledWith("projects")
  await press("Browse this computer")
  expect(setFolder).toHaveBeenLastCalledWith("D:\\Other")
})

test("A begun chat keeps its place: a sandbox opens a new session there", async () => {
  const {press, setFolder} = footer("c1")
  await press("projects")
  expect(setFolder).not.toHaveBeenCalled()
  expect(useDialogs().state["new-session"]).toMatchObject({open: true, payload: {folder: "forge://projects/workspace"}})
})
