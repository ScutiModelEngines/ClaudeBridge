import {expect, test, vi} from "vitest"

test("the steps show until they are hidden, and the choice is saved", async () => {
  const first = await import("./steps-shown")
  expect(first.stepsShown.value).toBe(true)
  first.showSteps(false)
  vi.resetModules()
  const again = await import("./steps-shown")
  expect(again.stepsShown.value).toBe(false)
  again.showSteps(true)
  vi.resetModules()
  expect((await import("./steps-shown")).stepsShown.value).toBe(true)
})
