import {isProse, linesAround, type PromptEdit} from "./prompt-edit"

interface Item {level: number; mark: string; body: string}
interface Block {start: number; end: number; items: Item[]; first: number; last: number; offset: number}

const itemLine = /^([ \t]*)([-*+]|\d{1,9}[.)])[ \t]+(.*)$/
const isItem = (line: string) => itemLine.test(line + (/(?:[-*+]|\d[.)])$/.test(line) ? " " : ""))
const lead = /^[ \t]*(?:[-*+]|\d{1,9}[.)])[ \t]/

/** The indent and the mark of a list item, "" for any other line. */
export const itemLead = (line: string) => lead.exec(line)?.[0] ?? ""
export const itemLevels = (lines: string[]) => readItems(lines).map(({level}) => level)

/** Where the text of the line at `offset` starts, after a list mark. */
export function bodyStart(text: string, offset: number): number {
  const {start, end} = linesAround(text, offset, offset)
  const mark = itemLead(text.slice(start, end))
  return mark && isProse(text, offset) ? start + mark.length : start
}
/** The end of the line above, when the caret is at the start of a list item that has one. */
export function beforeItem(text: string, caret: number): number | null {
  const {start} = linesAround(text, caret, caret)
  return start > 0 && caret > start && caret === bodyStart(text, caret) ? start - 1 : null
}
/** Backspace at the start of an item: one level out, then plain text. */
export function removeMark(text: string, caret: number): PromptEdit | null {
  const {start} = linesAround(text, caret, caret)
  if (caret === start || caret !== bodyStart(text, caret)) return null
  return moveListItems(text, caret, caret, -1) ?? {start, end: caret, text: "", caret: start}
}

const ordered = (mark: string) => /\d/.test(mark)

function readItems(lines: string[]): Item[] {
  const indents: number[] = []
  return lines.map((line) => {
    const [, space, mark, body] = itemLine.exec(line) ?? itemLine.exec(line + " ")!
    const indent = space.replace(/\t/g, "    ").length
    while (indents.length > 1 && indent < indents[indents.length - 1]) indents.pop()
    if (!indents.length || indent >= indents[indents.length - 1] + 2) indents.push(indent)
    return {level: indents.length - 1, mark, body}
  })
}

// Numbers follow the order of the items, and a nested item starts under the text of its parent, as Markdown needs.
function layOut(items: Item[]): {lines: string[]; bodyAt: number[]} {
  const marks: string[] = []
  const bodyAt: number[] = []
  const lines = items.map((item) => {
    const level = Math.min(item.level, marks.length)
    const before = marks[level]
    marks.length = level
    let mark = item.mark
    if (ordered(mark)) {
      const number = before && ordered(before) ? parseInt(before) + 1 : level || before ? 1 : parseInt(mark)
      mark = number + mark.slice(-1)
    }
    const lead = marks.map((parent) => " ".repeat(parent.length + 1)).join("") + mark + " "
    marks.push(mark)
    bodyAt.push(lead.length)
    return lead + item.body
  })
  return {lines, bodyAt}
}

// The run of list lines around the selection; null when a selected line is not a list item.
function blockAt(text: string, from: number, to: number): Block | null {
  if (!isProse(text, from)) return null
  let {start, end} = linesAround(text, from, to)
  if (!text.slice(start, end).split("\n").every(isItem)) return null
  const selected = {start, end}
  while (start > 0) {
    const above = linesAround(text, start - 1, start - 1)
    if (!isItem(text.slice(above.start, above.end))) break
    start = above.start
  }
  while (end < text.length) {
    const below = linesAround(text, end + 1, end + 1)
    if (!isItem(text.slice(below.start, below.end))) break
    end = below.end
  }
  const lines = text.slice(start, end).split("\n")
  const items = readItems(lines)
  const first = text.slice(start, selected.start).split("\n").length - 1
  const last = first + text.slice(selected.start, selected.end).split("\n").length - 1
  const lastLine = linesAround(text, to, to)
  const offset = Math.max(0, to - (lastLine.end - items[last].body.length))
  return {start, end, items, first, last, offset}
}

function edit(block: Block, items: Item[], at: number, offset: number): PromptEdit {
  const {lines, bodyAt} = layOut(items)
  const caret = block.start + lines.slice(0, at).reduce((sum, line) => sum + line.length + 1, 0) + bodyAt[at] + offset
  return {start: block.start, end: block.end, text: lines.join("\n"), caret}
}

/** A new line in a list starts the next item; in an empty item it moves one level out, then ends the list. */
export function continueList(text: string, from: number, to: number): PromptEdit | null {
  const block = blockAt(text, from, to)
  if (!block || block.first !== block.last) return null
  const {items, first, offset} = block
  const item = items[first]
  if (!item.body) {
    if (item.level) return moveListItems(text, from, to, -1)
    const line = linesAround(text, from, from)
    return {start: line.start, end: line.end, text: "", caret: line.start}
  }
  const fromOffset = Math.max(0, offset - (to - from))
  const split = [{...item, body: item.body.slice(0, fromOffset)}, {...item, body: item.body.slice(offset)}]
  return edit(block, [...items.slice(0, first), ...split, ...items.slice(first + 1)], first + 1, 0)
}

/** Moves the selected items one level in (1) or out (-1), with what is nested under them. Null when they cannot move. */
export function moveListItems(text: string, from: number, to: number, step: 1 | -1): PromptEdit | null {
  const block = blockAt(text, from, to)
  if (!block) return null
  const {items, first, last, offset} = block
  const level = items[first].level
  if (step === 1 ? first === 0 || items[first - 1].level < level : level === 0) return null
  let end = last
  while (items[end + 1]?.level > items[last].level) end++
  const moved = items.map((item, index) => index < first || index > end ? item : {...item, level: Math.max(0, item.level + step)})
  return edit(block, moved, last, offset)
}

/** Turns the selected lines into list items, or back into plain lines when they all are items of this kind. */
export function toggleList(text: string, from: number, to: number, numbered: boolean): PromptEdit | null {
  if (!isProse(text, from)) return null
  const {start, end} = linesAround(text, from, to)
  const lines = text.slice(start, end).split("\n")
  const block = {start, end, items: [], first: 0, last: lines.length - 1, offset: 0}
  const items = lines.map((line) => isItem(line) ? readItems([line])[0] : null)
  if (items.every((item) => item && ordered(item.mark) === numbered)) {
    const plain = items.map((item) => item!.body).join("\n")
    return {start, end, text: plain, caret: start + plain.length}
  }
  const levels = items.every(Boolean) ? itemLevels(lines) : lines.map(() => 0)
  const next = lines.flatMap((line, index) => !line.trim() && lines.length > 1 ? []
    : [{level: levels[index], mark: numbered ? "1." : "-", body: items[index]?.body ?? line.trim()}])
  if (!next.length) return null
  return edit(block, next, next.length - 1, next[next.length - 1].body.length)
}
