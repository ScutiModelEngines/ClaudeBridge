// @vitest-environment jsdom
import {mount} from "@vue/test-utils"
import {expect, it} from "vitest"
import FooterPicker from "./FooterPicker.vue"

it("The effort button shows its number, not a fallback icon", () => {
  const picker = mount(FooterPicker, {
    props: {name: "effort", choices: [], value: "medium", label: "Medium effort", buttonMark: "2", disabled: false},
    global: {stubs: {MenuPopover: true, teleport: true}}
  })
  const face = picker.get("#effort-button > span")
  expect(face.get("span").text()).toBe("2")
  expect(face.find("svg").exists()).toBe(false)
})
