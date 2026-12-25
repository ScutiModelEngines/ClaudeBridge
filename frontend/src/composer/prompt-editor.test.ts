import {flushPromises, mount} from "@vue/test-utils"
import {expect, test} from "vitest"
import {emptyTable} from "../lib/prompt-table"
import PromptEditor from "./PromptEditor.vue"

function setup(modelValue: string) {
  const wrapper = mount(PromptEditor, {attachTo: document.body, props: {modelValue, disabled: false, inputId: "prompt",
    "onUpdate:modelValue": (value: string) => { void wrapper.setProps({modelValue: value}) }}})
  return {wrapper, text: () => wrapper.props("modelValue"), cell: () => (document.activeElement as HTMLElement).dataset.cell,
    key: (key: string, shiftKey = false) => document.activeElement!.dispatchEvent(new KeyboardEvent("keydown", {key, shiftKey, bubbles: true, cancelable: true}))}
}

test("A table goes in at the caret, takes text cell by cell and comes out with its text joined", async () => {
  const {wrapper, text, cell, key} = setup("before\nafter")
  wrapper.vm.input()!.setSelectionRange(6, 6)
  await wrapper.vm.insertTable(emptyTable(2, 1))
  expect(text()).toBe("before\n\n|  |  |\n| --- | --- |\n\nafter")
  expect(cell()).toBe("0-0")
  await wrapper.find("[data-cell='0-0']").setValue("a|b")
  key("Tab")
  key("Tab")
  await flushPromises()
  expect(cell()).toBe("1-0")
  expect(text()).toBe("before\n\n| a\\|b |  |\n| --- | --- |\n|  |  |\n\nafter")
  wrapper.vm.act("column-left")
  await flushPromises()
  wrapper.vm.act("delete-row")
  await flushPromises()
  expect(text()).toBe("before\n\n|  | a\\|b |  |\n| --- | --- | --- |\n\nafter")
  wrapper.vm.act("delete-table")
  await flushPromises()
  expect(text()).toBe("before\nafter")
  expect(document.activeElement).toBe(wrapper.vm.input())
  wrapper.unmount()
})

test("Text set from outside keeps the focused text box, and a new line in an empty last row leaves the table", async () => {
  const {wrapper, text, key} = setup("one")
  const box = wrapper.vm.input()!
  box.focus()
  await wrapper.setProps({modelValue: "two"})
  expect(box.value).toBe("two")
  expect(document.activeElement).toBe(box)
  await wrapper.setProps({modelValue: "| a |\n| --- |\n| b |"})
  wrapper.find<HTMLTextAreaElement>("[data-cell='1-0']").element.focus()
  key("Enter", true)
  await flushPromises()
  key("Enter", true)
  await flushPromises()
  expect(text()).toBe("| a |\n| --- |\n| b |")
  expect(document.activeElement?.id).toBe("prompt")
  wrapper.unmount()
})
