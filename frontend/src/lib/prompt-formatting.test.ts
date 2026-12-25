import {expect, test} from "vitest"
import type {PromptEdit} from "./prompt-edit"
import {fenceEnd, fenceStart} from "./prompt-fences"
import {continueList, moveListItems, toggleList} from "./prompt-lists"
import {addColumn, addRow, deleteInTable, insertTable, moveInTable, pastedRows, typeInTable} from "./prompt-table"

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
const type = (typed: string): Change => (text, from, to) => typeInTable(text, from, to, typed)
const tab = (step: 1 | -1): Change => (text, from) => moveInTable(text, from, step)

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

test("Typing in a cell keeps the columns aligned", () => {
  const table = "| a¦   |     |\n| --- | --- |\n|     |     |"
  expect(run(table, type("b"))).toBe("| ab¦  |     |\n| --- | --- |\n|     |     |")
  expect(run("| abc¦ |\n| --- |\n| x   |", type("d"))).toBe("| abcd¦ |\n| ---- |\n| x    |")
  expect(run("| new ¦ |\n| ---- |", type("y"))).toBe("| new y¦ |\n| ----- |")
  expect(run("| a\\¦ |\n| --- |", type("|"))).toBe("| a\\|¦ |\n| --- |")
  expect(run("| a¦ |\n| :-: |\n| b |", type("|"))).toBe("| a   | ¦    |\n| :-: | --- |\n| b   |     |")
  expect(run("| ¦ab¦ |\n| --- |", type("c"))).toBe("| c¦   |\n| --- |")
  expect(run("| a¦ |\n| not a rule |", type("b"))).toBe(null)
  expect(run("| ¦a | b¦ |\n| --- | --- |", type("c"))).toBe(null)
})

test("Tab walks the cells and adds a row; a new line in an empty last row leaves the table", () => {
  expect(run("| a¦   | b   |\n| --- | --- |", tab(1))).toBe("| a   | b¦   |\n| --- | --- |")
  expect(run("| a   | b¦   |\n| --- | --- |", tab(1))).toBe("| a   | b   |\n| --- | --- |\n| ¦    |     |")
  expect(run("| a¦   |\n| --- |", tab(-1))).toBe(null)
  expect(run("| a   |\n| --- |\n| ¦    |", (text, from) => addRow(text, from))).toBe("| a   |\n| --- |\n\n¦")
  expect(run("| a¦   |\n| --- |\n| b   |", (text, from) => addRow(text, from))).toBe("| a   |\n| --- |\n| ¦    |\n| b   |")
})

test("Backspace deletes in the cell, then empty rows, columns and tables", () => {
  expect(run("| ab¦  |\n| --- |", deleteInTable)).toBe("| a¦   |\n| --- |")
  expect(run("| a   |\n| --- |\n| ¦    |", deleteInTable)).toBe("| a¦   |\n| --- |")
  expect(run("| a   | ¦    |\n| --- | --- |\n| b   |     |", deleteInTable)).toBe("| a¦   |\n| --- |\n| b   |")
  expect(run("| ¦    |     |\n| --- | --- |\n|     |     |", deleteInTable)).toBe("¦")
  expect(run("| a   | ¦b   |\n| --- | --- |", deleteInTable)).toBe("| a¦   | b   |\n| --- | --- |")
})

test("A table is set apart from the text around it, and copied cells become one", () => {
  expect(run("before¦\nafter", (text, from, to) => insertTable(text, from, to)))
    .toBe("before\n\n| ¦    |     |\n| --- | --- |\n|     |     |\n\nafter")
  expect(run("| a¦   |\n| --- |", (text, from) => addColumn(text, from))).toBe("| a   | ¦    |\n| --- | --- |")
  expect(pastedRows("<table>", "a\tb\r\n1\tx|y\r\n")).toEqual([["a", "b"], ["1", "x\\|y"]])
  expect(pastedRows("<p>", "a\tb\n1\t2")).toBe(null)
  expect(pastedRows("<table>", "just text")).toBe(null)
})
