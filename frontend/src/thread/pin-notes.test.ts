import {expect, test} from "vitest"
import {needsUnpinConfirm, parsePins, setPinNote, unavailablePinIds, pinsPersist} from "./pin-notes"

test("legacy pins retain identity through note edits, forks and rewinds", () => {
  const original = parsePins('["reply"]')
  const annotated = setPinNote(original, "reply", "Review")
  expect(needsUnpinConfirm(annotated, "reply")).toBe(true)
  expect(needsUnpinConfirm(original, "reply")).toBe(false)
  expect(setPinNote(annotated, "reply", "")).toEqual(original)
  expect(unavailablePinIds(annotated, new Set(["replacement"]))).toEqual(["reply"])
  expect(pinsPersist("bridge.local")).toBe(false)
})
