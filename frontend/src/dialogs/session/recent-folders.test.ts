// @vitest-environment jsdom
import {flushPromises, mount} from "@vue/test-utils"
import {reactive} from "vue"
import {expect, test, vi} from "vitest"
import {StoreKey, TransportKey} from "../../store/types"
import NewSessionForm from "./NewSessionForm.vue"

const menuStub = {template: "<div><slot /></div>", methods: {open() {}, close() {}, focusFirst() {}}}
let saved = ["D:\\Last", "D:\\Older"]

async function form() {
  const api = {getSettings: async () => ({default_cwd: "D:\\Default", recent_folders: saved}), pickFolder: async () => ({path: "D:\\Picked"}),
    rememberFolder: vi.fn(async (folder: string) => ({folders: saved = [folder, ...saved.filter((each) => each !== folder)]}))}
  const store = {state: reactive({activeId: null, byId: {}, providers: []}), actions: {loadProviders: async () => []}}
  const wrapper = mount(NewSessionForm, {global: {stubs: {teleport: true, MenuPopover: menuStub, HistoryList: true, TestButton: true, SelectMenu: true},
    provide: {[StoreKey as symbol]: store, [TransportKey as symbol]: api}}})
  await flushPromises()
  return {api, wrapper, folder: () => wrapper.get<HTMLInputElement>("[name=cwd]").element.value}
}

test("The form starts on the folder chosen last, also when no session was started there", async () => {
  const first = await form()
  expect(first.folder()).toBe("D:\\Last")
  await first.wrapper.get("[data-browse]").trigger("click")
  await flushPromises()
  first.wrapper.unmount()
  expect((await form()).folder()).toBe("D:\\Picked")
})

test("A recent folder fills the field and becomes the last one", async () => {
  const {api, wrapper, folder} = await form()
  await wrapper.findAll(".recent-folders button, [data-recent] ~ div button").find((each) => each.text() === "D:\\Older")!.trigger("click")
  await flushPromises()
  expect(folder()).toBe("D:\\Older")
  expect(api.rememberFolder).toHaveBeenLastCalledWith("D:\\Older")
})
