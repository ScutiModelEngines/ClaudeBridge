import {flushPromises, mount} from "@vue/test-utils"
import {afterEach, beforeAll, expect, test, vi} from "vitest"
import type {Transport, WorkflowTask} from "../api/types"
import {createStore} from "../store/store"
import {StoreKey, TransportKey} from "../store/types"
import {askConfirm, useDialogs} from "../ui/dialogs"
import {toastState} from "../ui/toasts"
import ConfirmDialog from "./ConfirmDialog.vue"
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
