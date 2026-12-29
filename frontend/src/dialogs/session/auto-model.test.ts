// @vitest-environment jsdom
import {flushPromises, mount} from "@vue/test-utils"
import {reactive} from "vue"
import {expect, test, vi} from "vitest"
import {StoreKey, TransportKey} from "../../store/types"
import NewSessionForm from "./NewSessionForm.vue"

const tiers = ["freemodels-light", "freemodels-standard", "freemodels-heavy"]

async function form(down: string[] = []) {
  const providers = [{id: "freemodels", label: "FreeRouter", models: tiers, unavailable_models: down}]
  const createSession = vi.fn(async () => ({id: "s"}))
  const api = {getSettings: async () => ({default_cwd: "D:\\Work", default_effort: "medium", default_permission_mode: "default"}),
    rememberFolder: async () => ({folders: []})}
  const store = {state: reactive({activeId: null, byId: {}, providers: []}), actions: {loadProviders: async () => providers, createSession}}
  const wrapper = mount(NewSessionForm, {global: {stubs: {teleport: true, HistoryList: true, TestButton: true, RecentFoldersButton: true, SelectMenu: true},
    provide: {[StoreKey as symbol]: store, [TransportKey as symbol]: api}}})
  await flushPromises()
  const model = () => wrapper.findAllComponents({name: "SelectMenu"}).find((each) => each.props("label") === "Model")!
  return {wrapper, createSession, model}
}

test("Auto is offered but not preselected, and starts the session on Standard with Auto on", async () => {
  const {wrapper, createSession, model} = await form()
  expect(model().props("options")[0]).toMatchObject({value: "auto", disabled: false})
  expect(model().props("value")).toBe("freemodels-standard")
  model().vm.$emit("update:value", "auto")
  await wrapper.get("form").trigger("submit")
  expect(createSession).toHaveBeenCalledWith(expect.objectContaining({model: "freemodels-standard", auto: true}))
})

test("Auto cannot be picked while no model is available", async () => {
  const {model} = await form(tiers)
  expect(model().props("options")[0]).toMatchObject({value: "auto", disabled: true})
})
