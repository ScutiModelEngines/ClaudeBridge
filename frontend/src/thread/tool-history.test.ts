import {expect, test} from "vitest"
import {cardsFor} from "./tool-calls"
import {toolIndex, searchToolIndex} from "./tool-history"

test("search preserves individual outcomes on one card and excludes private payloads", () => {
  const block = {type: "tool_use", name: "Edit", input: {file_path: "src/main.ts", new_string: "private"}}
  const work = cardsFor([
    {toolId: "a", block, info: {complete: true, is_error: true, content: "private"}},
    {toolId: "b", block, info: {complete: true}},
    {toolId: "c", block},
  ])
  const index = toolIndex([{kind: "turn", key: "one", answer: [], work, steps: 3, done: []}])
  expect(work).toHaveLength(1)
  expect(index).toMatchObject({total: 3, partial: true, missing: 1})
  expect(searchToolIndex(index, "failed MAIN.ts").total).toBe(1)
  expect(searchToolIndex(index, "complete").groups[0].entries[0]).toMatchObject({cardKey: "a", id: "one:b"})
  expect(JSON.stringify(index)).not.toContain("private")
})
