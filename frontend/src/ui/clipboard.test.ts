import {afterEach, expect, test, vi} from "vitest"
import {copyText, pastedText} from "./clipboard"

const clipboard = (value: unknown) => Object.defineProperty(navigator, "clipboard", {configurable: true, value})
afterEach(() => { document.body.innerHTML = ""; clipboard(undefined) })

test.each([undefined, {writeText: () => Promise.reject(new Error("refused"))}])("Without the clipboard API a copy goes through a selection", async (api) => {
  clipboard(api)
  document.body.innerHTML = "<button></button>"
  const button = document.querySelector("button")!
  button.focus()
  let copied = ""
  document.execCommand = vi.fn(() => { copied = (document.activeElement as HTMLTextAreaElement).value; return true })
  await copyText("text")
  expect(copied).toBe("text")
  expect(document.querySelector("textarea")).toBeNull()
  expect(document.activeElement).toBe(button)
  document.execCommand = () => false
  await expect(copyText("text")).rejects.toThrow("Copy failed")
})

test("A copy keeps what is selected on the page", async () => {
  clipboard(undefined)
  document.body.innerHTML = "<p>selected</p>"
  document.getSelection()!.selectAllChildren(document.querySelector("p")!)
  document.execCommand = () => true
  await copyText("text")
  expect(String(document.getSelection())).toBe("selected")
})

test("Without the clipboard API a paste says what to press", async () => {
  clipboard(undefined)
  await expect(pastedText()).rejects.toThrow("Ctrl+V")
})
