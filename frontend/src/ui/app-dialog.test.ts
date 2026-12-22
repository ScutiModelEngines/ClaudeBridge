import {mount} from "@vue/test-utils"
import {beforeAll, expect, test} from "vitest"
import AppDialog from "./AppDialog.vue"

// jsdom has no modal dialogs and no layout.
beforeAll(() => {
  HTMLDialogElement.prototype.showModal = function () { this.open = true }
  HTMLDialogElement.prototype.close = function () { this.open = false; this.dispatchEvent(new Event("close")) }
})

function show(slot: string) {
  const wrapper = mount(AppDialog, {props: {open: true}, slots: {default: slot}, attachTo: document.body})
  const node = wrapper.element as HTMLDialogElement
  node.getBoundingClientRect = () => new DOMRect(100, 100, 200, 200)
  const send = (type: string, x: number) => node.dispatchEvent(new MouseEvent(type, {bubbles: true, clientX: x, clientY: 150}))
  return {node, send}
}

test("A press outside closes the dialog; one that starts inside does not", () => {
  const {node, send} = show("<p>Text</p>")
  send("pointerdown", 150)
  send("click", 10)
  expect(node.open).toBe(true)
  send("pointerdown", 10)
  send("click", 10)
  expect(node.open).toBe(false)
})

test("Escape closes the dialog, but not while its Cancel is disabled", () => {
  const free = show("<button data-close>Cancel</button>").node
  free.dispatchEvent(new Event("cancel", {cancelable: true}))
  expect(free.open).toBe(false)
  const busy = show("<button data-close disabled>Cancel</button>")
  busy.node.dispatchEvent(new Event("cancel", {cancelable: true}))
  busy.send("pointerdown", 10)
  busy.send("click", 10)
  expect(busy.node.open).toBe(true)
})
