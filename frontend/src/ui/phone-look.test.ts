import {mount} from "@vue/test-utils"
import {afterEach, expect, test, vi} from "vitest"
import {h, nextTick} from "vue"
import MenuPopover from "./MenuPopover.vue"
import {narrow} from "./narrow"
import {positionMenu} from "./useMenuPosition"

afterEach(() => { narrow.value = false })

test("on phones a press beside the sheet closes a menu, a press in it does not", async () => {
  const page = mount(MenuPopover, {attrs: {"aria-label": "Actions"}, slots: {default: () => h("span", {class: "inside"}, "Text")}})
  const menu = page.get<HTMLElement>(".menu")
  const hide = menu.element.hidePopover = vi.fn()
  const inside = page.get(".inside")
  expect(page.find(".menu-title").exists()).toBe(false)
  narrow.value = true
  await nextTick()
  expect(page.get(".menu-title").text()).toBe("Actions")
  menu.element.matches = () => true // jsdom has no popovers
  await inside.trigger("click")
  expect(hide).not.toHaveBeenCalled()
  await menu.trigger("click")
  expect(hide).toHaveBeenCalledOnce()
})

test("on phones a menu drops its place, but the slash menu stays at the message box", () => {
  const point = {x: 40, y: 50}
  const menu = document.createElement("div")
  positionMenu(menu, {point})
  expect(menu.style.left).not.toBe("")
  narrow.value = true
  positionMenu(menu, {point})
  expect([menu.style.left, menu.style.top, menu.style.width, menu.dataset.placed]).toEqual(["", "", "", ""])
  menu.id = "slash-menu"
  positionMenu(menu, {point})
  expect(menu.style.left).not.toBe("")
})
