import {expect, it} from "vitest"
import {effectScope, nextTick, ref} from "vue"
import {useLastCount} from "./last-count"

it("starts with the number of rows of the last visit", async () => {
  const count = ref<number>()
  const visit = () => effectScope().run(() => useLastCount("test", () => count.value))!
  const first = visit()
  expect(first.value).toBe(3)
  count.value = 0
  await nextTick()
  expect(first.value).toBe(0)
  count.value = undefined
  expect(visit().value).toBe(0)
})

it("ignores a broken saved number", () => {
  localStorage.setItem("ccb.count.broken", "x")
  expect(effectScope().run(() => useLastCount("broken", () => undefined, 5))!.value).toBe(5)
})
