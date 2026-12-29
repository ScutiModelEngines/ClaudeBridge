import {expect, test, vi} from "vitest"
import {clearLibraryMemory, createLibraryStore, fillTemplate, variablesOf} from "./prompt-library"
import {insertPrompt} from "./prompt-insert"
import {clearSelection, saveSelection, savedSelectionFor} from "./prompt-selection"
import type {PromptField} from "./prompt-field"

test("variables are distinct and substitutions are literal", () => {
  const body = "{{x}} {{x}} {{y_2}} {{other braces}}"
  expect(variablesOf(body)).toEqual(["x", "y_2"])
  expect(fillTemplate(body, {x: "{{y_2}}", y_2: "$&"})).toBe("{{y_2}} {{y_2}} $& {{other braces}}")
})

test("library validates edits and keeps failed saves retryable", () => {
  clearLibraryMemory()
  const library = createLibraryStore("memory")
  const item = library.create("Review", "Check")
  expect(() => library.create(" review ", "Other")).toThrow()
  expect(() => library.update(item.id, "New", " ")).toThrow()
  library.update(item.id, "New", "Changed")
  library.remove(item.id)
  expect(library.templates).toEqual([])
  vi.stubGlobal("localStorage", undefined)
  try {
    const device = createLibraryStore("device")
    device.create("Name", "Body")
    expect(device.error).toBeTruthy()
    vi.stubGlobal("localStorage", {setItem: vi.fn()})
    expect(device.retry()).toBe(true)
  } finally { vi.unstubAllGlobals() }
})

test("cancelling leaves the draft intact and insertion replaces only the saved range", async () => {
  const input = document.createElement("textarea")
  input.value = "a draft!"
  saveSelection("chat", 2, 7)
  expect(savedSelectionFor("other")).toBeNull()
  clearSelection()
  expect(savedSelectionFor("chat")).toBeNull()
  expect(input.value).toBe("a draft!")
  const changed = vi.fn()
  input.addEventListener("input", changed)
  await insertPrompt({input: () => input as unknown as PromptField}, "test", {start: 2, end: 7})
  expect(input.value).toBe("a test!")
  expect(changed).toHaveBeenCalledTimes(1)
})
