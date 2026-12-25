import {expect, test} from "vitest"
import type {PromptEdit} from "./prompt-edit"
import {fenceEnd, fenceStart} from "./prompt-fences"
import {continueList, moveListItems, toggleList} from "./prompt-lists"
import {copiedCells, emptyTable, fillCells, toParts, toText} from "./prompt-table"

// "¦" marks the caret; two of them mark a selection.
type Change = (text: string, from: number, to: number) => PromptEdit | null
function run(marked: string, change: Change): string | null {
  const text = marked.replace(/¦/g, "")
  const from = marked.indexOf("¦")
  const edit = change(text, from, marked.lastIndexOf("¦") - (marked.lastIndexOf("¦") > from ? 1 : 0))
  if (!edit) return null
  const next = text.slice(0, edit.start) + edit.text + text.slice(edit.end)
  return next.slice(0, edit.caret) + "¦" + next.slice(edit.caret)
}

test("A new line continues a list, numbers the items after it and ends the list from an empty item", () => {
  expect(run("- one¦", continueList)).toBe("- one\n- ¦")
  expect(run("1. one¦two\n2. three", continueList)).toBe("1. one\n2. ¦two\n3. three")
  expect(run("- one\n- ¦", continueList)).toBe("- one\n¦")
  expect(run("1. one\n   - ¦", continueList)).toBe("1. one\n- ¦")
  expect(run("plain¦", continueList)).toBe(null)
  expect(run(`${fenceStart}- code¦${fenceEnd}`, continueList)).toBe(null)
})

test("Items move in and out with their children, under the text of their parent", () => {
  expect(run("1. a\n2. b¦\n3. c", (text, from, to) => moveListItems(text, from, to, 1))).toBe("1. a\n   1. b¦\n2. c")
  expect(run("1. a\n   1. b¦\n      - c\n2. d", (text, from, to) => moveListItems(text, from, to, -1))).toBe("1. a\n2. b¦\n   - c\n3. d")
  expect(run("- a¦", (text, from, to) => moveListItems(text, from, to, 1))).toBe(null)
  expect(run("- a¦", (text, from, to) => moveListItems(text, from, to, -1))).toBe(null)
  const ten = Array.from({length: 10}, (_, index) => `${index + 1}. x`).join("\n")
  expect(run(ten + "\n11. y¦", (text, from, to) => moveListItems(text, from, to, 1))).toBe(ten + "\n    1. y¦")
})

test("The list buttons turn lines into items and back", () => {
  const numbers: Change = (text, from, to) => toggleList(text, from, to, true)
  const bullets: Change = (text, from, to) => toggleList(text, from, to, false)
  expect(run("¦", bullets)).toBe("- ¦")
  expect(run("¦a\nb¦", numbers)).toBe("1. a\n2. b¦")
  expect(run("¦1. a\n2. b¦", bullets)).toBe("- a\n- b¦")
  expect(run("¦- a\n- b¦", bullets)).toBe("a\nb¦")
})

test("Text splits at its tables and joins to the same Markdown", () => {
  const text = "Intro\n\n| a | b\\|c |\n| --- | :-: |\n| 1 |  |\n\nAfter"
  expect(toParts(text)).toEqual([{kind: "text", text: "Intro"},
    {kind: "table", rows: [["a", "b|c"], ["1", ""]], rules: ["---", ":-:"]}, {kind: "text", text: "After"}])
  expect(toText(toParts(text))).toBe(text)
  expect(toParts("| a |\n| --- |").map(({kind}) => kind)).toEqual(["text", "table", "text"])
  const plain = ["", "a\n\n", "| a |\n| b |", "```\n| a |\n| --- |\n```", `${fenceStart}x\n| a |\n| --- |${fenceEnd}`]
  for (const each of plain) expect(toParts(each)).toEqual([{kind: "text", text: each}])
})

test("Copied cells fill the table from a cell on and make it grow", () => {
  expect(fillCells(emptyTable(2, 1), 0, 1, [["a", "b"], ["c", "d"]]).rows).toEqual([["", "a", "b"], ["", "c", "d"]])
  const data = (html: string, plain: string) => ({getData: (type: string) => type === "text/html" ? html : plain}) as DataTransfer
  expect(copiedCells(data("<table>", "a\tb\r\n1\tx|y\r\n"))).toEqual([["a", "b"], ["1", "x|y"]])
  expect(copiedCells(data("<p>", "a\tb\n1\t2"))).toBe(null)
  expect(copiedCells(data("<table>", "one cell"))).toBe(null)
})
