import {flushPromises, mount} from "@vue/test-utils"
import {afterEach, beforeAll, expect, test, vi} from "vitest"
import type {Transport, WorkflowTask} from "../api/types"
import {createStore} from "../store/store"
import {StoreKey, TransportKey} from "../store/types"
import {askConfirm, useDialogs} from "../ui/dialogs"
import {toastState} from "../ui/toasts"
import ConfirmDialog from "./ConfirmDialog.vue"
import HistoryList from "./session/HistoryList.vue"
import WorkflowDialog from "./workflow/WorkflowDialog.vue"

// jsdom has no modal dialogs.
beforeAll(() => {
  HTMLDialogElement.prototype.showModal = function () { this.open = true }
  HTMLDialogElement.prototype.close = function () { this.open = false; this.dispatchEvent(new Event("close")) }
})
afterEach(() => { document.body.innerHTML = "" })

test("Every confirm focuses its action, destructive or not", async () => {
  const wrapper = mount(ConfirmDialog, {attachTo: document.body})
  void askConfirm({title: "Delete?", text: "", label: "Delete", run: () => {}})
  await flushPromises()
  expect(document.activeElement?.textContent).toBe("Delete")
  useDialogs().close("confirm")
  await flushPromises()
  const answer = askConfirm({title: "Go?", text: "", label: "Go", danger: false, run: () => {}})
  await flushPromises()
  expect(document.activeElement?.textContent).toBe("Go")
  await wrapper.find("form").trigger("submit")
  expect(await answer).toBe(true)
  wrapper.unmount()
})

test("A failed confirm stays open and shows the error as a toast", async () => {
  const wrapper = mount(ConfirmDialog, {attachTo: document.body})
  void askConfirm({title: "Delete?", text: "", label: "Delete", run: async () => { throw new Error("in use") }})
  await flushPromises()
  await wrapper.find("form").trigger("submit")
  await flushPromises()
  expect(toastState.toasts.map(({text}) => text)).toEqual(["in use"])
  expect(useDialogs().isOpen("confirm")).toBe(true)
  useDialogs().close("confirm")
  wrapper.unmount()
})

test("The workflow dialog adds a task with the session's provider and shows the list", async () => {
  const task = {id: "1", title: "T", status: "pending", model: "sonnet", files: ["a.py"], depends_on: []} as unknown as WorkflowTask
  const changeWorkflow = vi.fn(async () => [task])
  const transport = {
    openEvents: () => () => {}, getWorkflow: async () => [], changeWorkflow,
    listProviders: async () => [{id: "codex", label: "Codex", models: ["haiku", "sonnet"]}],
    createSession: async () => ({id: "s", title: "S", provider: "codex", state: "idle"}),
  } as unknown as Transport
  const store = createStore(transport)
  await store.actions.createSession({} as never)
  const wrapper = mount(WorkflowDialog, {attachTo: document.body, global: {provide: {[StoreKey as symbol]: store, [TransportKey as symbol]: transport}}})
  useDialogs().open("workflow")
  await flushPromises()
  await wrapper.find("[name=title]").setValue("T")
  await wrapper.find("[name=prompt]").setValue("Do it")
  await wrapper.find("[name=files]").setValue("a.py\n\n b.py ")
  await wrapper.find("[data-next]").trigger("click")
  await flushPromises()
  expect(document.activeElement?.textContent).toContain("Same as session (Codex)")
  await wrapper.find("form[data-add]").trigger("submit")
  await flushPromises()
  expect(changeWorkflow).toHaveBeenCalledWith("s", {action: "add", title: "T", prompt: "Do it", provider: "", model: "sonnet", effort: "", files: ["a.py", "b.py"], depends_on: []})
  expect(wrapper.find("[data-tasks] section").text()).toContain("T · pending")
  wrapper.unmount()
})

test("Chats still being deleted stay out of the Continue list when it is opened again", async () => {
  const left = new Set(["one", "two", "three"])
  let recycle = () => {}
  const transport = {
    openEvents: () => () => {},
    listHistory: async () => [...left].map((id) => ({id, title: id, cwd: "D:/x", modified: 1, provider: "codex", model: "sonnet"})),
    deleteHistory: (id: string) => new Promise<void>((resolve) => { recycle = () => { left.delete(id); resolve() } }),
  } as unknown as Transport
  const open = () => mount(HistoryList, {props: {busy: false}, attachTo: document.body, global: {provide: {[StoreKey as symbol]: createStore(transport), [TransportKey as symbol]: transport}}})
  const confirm = mount(ConfirmDialog, {attachTo: document.body})
  const titles = (list: ReturnType<typeof open>) => list.findAll(".history-row > span:first-child").map((row) => row.text())
  const first = open()
  await flushPromises()
  await first.findAll(".history-row")[0]!.trigger("click", {ctrlKey: true})
  await first.findAll(".history-row")[1]!.trigger("click", {ctrlKey: true})
  await first.find("#cli-delete").trigger("click")
  await flushPromises()
  await confirm.find("form").trigger("submit")
  await flushPromises()
  expect(titles(first)).toEqual(["three"])
  first.unmount()
  const again = open()
  await flushPromises()
  expect(titles(again)).toEqual(["three"])
  for (let step = 0; step < 2; step++) { recycle(); await flushPromises() }
  expect([...left]).toEqual(["three"])
  expect(titles(again)).toEqual(["three"])
  again.unmount()
  confirm.unmount()
})
