import {flushPromises, mount, type VueWrapper} from "@vue/test-utils"
import {nextTick} from "vue"
import {beforeAll, beforeEach, expect, test, vi} from "vitest"
import type {SessionRow, Transport} from "../api/types"
import {createStore} from "../store/store"
import {FakeKey, StoreKey, TransportKey} from "../store/types"
import {runAction} from "./actions"
import Composer from "./Composer.vue"
import type {PromptField} from "./prompt-field"
import PermissionCard from "./PermissionCard.vue"

// jsdom has no popovers.
beforeAll(() => {
  HTMLElement.prototype.showPopover = HTMLElement.prototype.hidePopover = () => {}
  const matches = Element.prototype.matches
  Element.prototype.matches = function (selector: string) { return !/:popover-open|:modal/.test(selector) && matches.call(this, selector) }
  const query = Document.prototype.querySelector
  Document.prototype.querySelector = function (selector: string) { return /:modal/.test(selector) ? null : query.call(this, selector) }
})
beforeEach(() => sessionStorage.clear())

function setup(component: object, overrides: Partial<Transport>) {
  const transport = {openEvents: () => () => {}, patchSession: async () => ({}), listSkills: async () => [], ...overrides} as unknown as Transport
  const store = createStore(transport)
  for (const id of ["b", "a"]) store.dispatch({type: "ui:session", session: {id, title: "Named", state: "idle"} as SessionRow})
  store.actions.select("a")
  const wrapper = mount(component, {attachTo: document.body, global: {provide: {
    [StoreKey as symbol]: store, [TransportKey as symbol]: transport, [FakeKey as symbol]: false}}})
  return {store, wrapper}
}

function promptOf(wrapper: VueWrapper) {
  const box = wrapper.find<PromptField>("#prompt")
  return Object.assign(box, {type: async (text: string) => {
    box.element.setRangeText(text, 0, box.element.value.length, "end")
    box.element.dispatchEvent(new InputEvent("input", {bubbles: true}))
    await nextTick()
  }})
}

test("Each session keeps its own draft", async () => {
  const {store, wrapper} = setup(Composer, {})
  const box = promptOf(wrapper)
  await box.type("for a")
  store.actions.select("b")
  await flushPromises()
  expect(box.element.value).toBe("")
  store.actions.select("a")
  await flushPromises()
  expect(box.element.value).toBe("for a")
  wrapper.unmount()
})

test("A failed send puts the text back and shows the error", async () => {
  const {store, wrapper} = setup(Composer, {sendMessage: async () => { throw new Error("offline") }})
  const box = promptOf(wrapper)
  await box.type("hello")
  await box.trigger("keydown", {key: "Enter"})
  await flushPromises()
  expect(box.element.value).toBe("hello")
  expect(store.state.byId.a.notice?.text).toBe("offline")
  wrapper.unmount()
})

test("Editing a waiting message brings its text back only when it was taken back", async () => {
  for (const fails of [false, true]) {
    const {store, wrapper} = setup(Composer, {unqueue: async () => { if (fails) throw new Error("already read") }})
    store.dispatch({type: "waiting", session_id: "a", seq: 1, items: [{id: "w", text: "held", mode: "steer"}]})
    const box = promptOf(wrapper)
    await box.type("draft")
    await wrapper.find("[aria-label='Edit message']").trigger("click")
    await flushPromises()
    expect(box.element.value).toBe(fails ? "draft" : "held\ndraft")
    expect(store.state.byId.a.notice?.text).toBe(fails ? "already read" : undefined)
    wrapper.unmount()
  }
})

test("A message sent while a retry is still rewinding goes out after it, to its own chat", async () => {
  for (const [other, fails] of [[false, false], [true, false], [false, true]]) {
    const sendMessage = vi.fn(async () => {})
    const {store, wrapper} = setup(Composer, {sendMessage})
    let finish = () => {}
    const retry = runAction(store, "retry", () => new Promise<void>((resolve, reject) => { finish = () => fails ? reject(new Error("no rewind")) : resolve() }))
    const box = promptOf(wrapper)
    await box.type("hello")
    await box.trigger("keydown", {key: "Enter"})
    await flushPromises()
    expect(sendMessage).not.toHaveBeenCalled()
    expect(box.element.value).toBe("")
    if (other) store.actions.select("b")
    finish()
    await retry
    await flushPromises()
    if (fails) {
      expect(sendMessage).not.toHaveBeenCalled()
      expect(box.element.value).toBe("hello")
      expect(store.state.byId.a.notice?.text).toBe("no rewind")
    } else {
      expect(sendMessage).toHaveBeenCalledOnce()
      expect((sendMessage.mock.calls as unknown[][])[0]!.slice(0, 2)).toEqual(["a", "hello"])
    }
    wrapper.unmount()
    sessionStorage.clear()
  }
})

test("A permission request focuses Allow, and each button sends its own answer", async () => {
  const answerPermission = vi.fn(async () => {})
  const {store, wrapper} = setup(PermissionCard, {answerPermission})
  const ask = (seq: number, id: string) => store.dispatch({type: "permission_request", session_id: "a", seq, request_id: id, name: "Bash",
    input: {command: "ls"}, suggestions: [{} as never]})
  for (const [index, [button, behavior, always]] of ([["allow", "allow", false], ["always", "allow", true], ["deny", "deny", false]] as const).entries()) {
    ask(index + 1, "p" + index)
    await flushPromises()
    expect(document.activeElement?.id).toBe("allow")
    await wrapper.find(`[data-permission=${button}]`).trigger("click")
    await flushPromises()
    expect(answerPermission).toHaveBeenLastCalledWith("a", "p" + index, behavior, always)
  }
  expect(wrapper.find<HTMLElement>("#permission").element.hidden).toBe(true)
  wrapper.unmount()
})
