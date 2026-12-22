import {expect, test, vi} from "vitest"
import {trackPressFocus} from "./press-focus"

// jsdom has no pointer events.
vi.stubGlobal("PointerEvent", MouseEvent)

test("A press hides focus outlines until the keyboard moves the focus", () => {
  document.body.innerHTML = "<button></button><input>"
  const [button, input] = [...document.body.children]
  const hidden = () => "press" in document.documentElement.dataset
  const press = () => button.dispatchEvent(new Event("pointerdown", {bubbles: true}))
  const key = (target: Element, name: string) => target.dispatchEvent(new KeyboardEvent("keydown", {key: name, bubbles: true}))
  trackPressFocus()
  expect(hidden()).toBe(false)
  press()
  key(button, "Escape")
  key(input, "a")
  key(input, "ArrowLeft")
  expect(hidden()).toBe(true)
  key(input, "Tab")
  expect(hidden()).toBe(false)
  press()
  key(button, "ArrowDown")
  expect(hidden()).toBe(false)
})

test("The outlined element counts as hovered, and a press ends that", () => {
  document.body.innerHTML = "<div><button></button><button></button></div>"
  const [row] = document.body.children, [first, second] = [...row.children] as HTMLButtonElement[]
  const seen: string[] = []
  for (const type of ["pointermove", "pointerleave"]) row.addEventListener(type, () => seen.push(type))
  const lit = () => [...document.querySelectorAll("[data-lit]")]
  document.body.dispatchEvent(new KeyboardEvent("keydown", {key: "Tab", bubbles: true}))
  first.focus()
  expect(lit()).toEqual([first])
  second.focus()
  expect(lit()).toEqual([second])
  expect(seen).toEqual(["pointermove", "pointermove"])
  second.dispatchEvent(new Event("pointerdown", {bubbles: true}))
  expect(lit()).toEqual([])
  expect(seen.pop()).toBe("pointerleave")
})
