import {mount} from "@vue/test-utils"
import {beforeEach, expect, test, vi} from "vitest"
import {nextTick, reactive, ref} from "vue"
import type {Store} from "../store/types"
import {useTypeFocus} from "./type-focus"

const query = Document.prototype.querySelector
let coarse = false
beforeEach(() => {
  coarse = false
  vi.stubGlobal("matchMedia", () => ({matches: coarse}))
  // jsdom does not know :popover-open.
  Document.prototype.querySelector = function (selector: string) { return selector.includes(":popover-open") ? null : query.call(this, selector) }
})

function setup() {
  const state = reactive({activeId: "a" as string | null, byId: {a: {}, b: {}} as Record<string, {pendingPermission?: object}>})
  const welcome = ref(false)
  const focusBox = vi.fn()
  const wrapper = mount({
    setup() { useTypeFocus({state} as unknown as Store, welcome, focusBox) },
    template: `<button id="other"></button><input id="search"><div id="side-panel"><button id="row"></button></div>`,
  }, {attachTo: document.body})
  const at = (id: string) => document.getElementById(id)!.focus()
  const key = (init: KeyboardEventInit) => document.activeElement!.dispatchEvent(new KeyboardEvent("keydown", {bubbles: true, ...init}))
  return {state, welcome, focusBox, wrapper, at, key}
}

test("Only a typed character outside other fields goes to the message box", () => {
  const {welcome, focusBox, wrapper, at, key} = setup()
  at("other")
  for (const init of [{key: " "}, {key: "Enter"}, {key: "Tab"}, {key: "c", ctrlKey: true}, {key: "x", altKey: true}]) key(init)
  at("search")
  key({key: "a"})
  welcome.value = true
  at("other")
  key({key: "a"})
  expect(focusBox).not.toHaveBeenCalled()
  welcome.value = false
  key({key: "a"})
  key({key: "@", ctrlKey: true, altKey: true, modifierAltGraph: true})
  expect(focusBox).toHaveBeenCalledTimes(2)
  wrapper.unmount()
})

test("Returning to the window and switching tabs focus the message box", async () => {
  const {state, focusBox, wrapper, at} = setup()
  const back = () => window.dispatchEvent(new Event("focus"))
  back()
  expect(focusBox).toHaveBeenCalledTimes(1)
  at("other")
  state.activeId = "b"
  await nextTick()
  expect(focusBox).toHaveBeenCalledTimes(2)

  at("row")
  state.activeId = "a"
  await nextTick()
  at("search")
  back()
  at("other")
  state.byId.a.pendingPermission = {}
  back()
  state.byId.a.pendingPermission = undefined
  coarse = true
  back()
  expect(focusBox).toHaveBeenCalledTimes(2)
  wrapper.unmount()
})
