import {isProse, linesAround, type PromptEdit} from "./prompt-edit"

// shortcut: columns line up by character count, so double-width letters (CJK, emoji) shift them. Measure text when that matters.
interface Table {start: number; end: number; head: string[]; rules: string[]; body: string[][]; row: number; column: number}
interface Place {row: number; column: number; offset: number}

const ruleCell = /^\s*:?-+:?\s*$/
const isRow = (line: string) => /^\|.*\|[ \t]*$/.test(line)

// The text between the bars; `\|` is part of a cell.
function split(line: string): string[] {
  const parts = [""]
  for (const part of line.match(/\\[^]|[^\\|]+|[\\|]/g) ?? []) {
    if (part === "|") parts.push("")
    else parts[parts.length - 1] += part
  }
  return parts
}
const cellsOf = (line: string) => split(line.trimEnd()).slice(1, -1)

/** Whether these lines start with a table: a heading row, then a rule row with as many cells. */
export function startsTable(lines: string[]): boolean {
  if (lines.length < 2 || !isRow(lines[0]) || !isRow(lines[1])) return false
  const rules = cellsOf(lines[1])
  return rules.length > 0 && rules.length === cellsOf(lines[0]).length && rules.every((cell) => ruleCell.test(cell))
}

/** Columns only line up in a font with one letter width. */
export const hasTable = (text: string) => text.split("\n").some((_, at, lines) => startsTable(lines.slice(at, at + 2)))

function tableAt(text: string, caret: number): Table | null {
  const line = linesAround(text, caret, caret)
  if (!isRow(text.slice(line.start, line.end)) || !isProse(text, caret)) return null
  let {start, end} = line
  while (start > 0) {
    const above = linesAround(text, start - 1, start - 1)
    if (!isRow(text.slice(above.start, above.end))) break
    start = above.start
  }
  while (end < text.length) {
    const below = linesAround(text, end + 1, end + 1)
    if (!isRow(text.slice(below.start, below.end))) break
    end = below.end
  }
  const lines = text.slice(start, end).split("\n")
  if (!startsTable(lines)) return null
  const [head, rules, ...body] = lines.map(cellsOf)
  const at = text.slice(start, line.start).split("\n").length - 1
  if (at === 1) return null // the rule row is edited as plain text
  const column = Math.min(split(text.slice(line.start, caret)).length - 2, head.length - 1)
  return {start, end, head, rules, body, row: at ? at - 1 : 0, column: Math.max(0, column)}
}

const rowsOf = (table: Table) => [table.head, ...table.body]
const padded = (cell: string, width: number) => cell + " ".repeat(Math.max(0, width - cell.length))

// `rows` holds the text of the cells; the cell of the caret may keep a space at its end while it is typed.
function layOut(table: Table, rows: string[][], rules: string[], place: Place): PromptEdit {
  const grid = rows.map((row) => rules.map((_, column) => row[column] ?? ""))
  const widths = rules.map((_, column) => Math.max(3, ...grid.map((row) => row[column].length)))
  const line = (cells: string[]) => "| " + cells.join(" | ") + " |"
  const lines = grid.map((row) => line(row.map((cell, column) => padded(cell, widths[column]))))
  lines.splice(1, 0, line(rules.map((rule, column) => {
    const [left, right] = [rule.trim().startsWith(":") ? ":" : "", rule.trim().endsWith(":") ? ":" : ""]
    return left + "-".repeat(widths[column] - left.length - right.length) + right
  })))
  const above = place.row ? place.row + 1 : 0
  const caret = table.start + above * (lines[0].length + 1) + 2
    + widths.slice(0, place.column).reduce((sum, width) => sum + width + 3, 0) + place.offset
  return {start: table.start, end: table.end, text: lines.join("\n"), caret}
}

const trimmed = (table: Table) => rowsOf(table).map((row) => row.map((cell) => cell.trim()))

// The text of the caret's cell on both sides of the selection; null when the selection leaves the cell.
function cellParts(text: string, table: Table, from: number, to: number): {left: string; right: string} | null {
  const line = linesAround(text, from, to)
  const before = split(text.slice(line.start, from))
  const tail = split(text.slice(to, line.end))
  if (split(text.slice(from, to)).length > 1 || text.slice(from, to).includes("\n") || before.length < 2 || tail.length < 2) return null
  const left = before[before.length - 1].trimStart()
  const right = tail[0].trimEnd()
  // One space at the end is being typed; more is the padding of the column.
  return {left: right || !/ {2}$/.test(left) ? left : left.trimEnd() + (left.trim() ? " " : ""), right: left ? right : right.trimStart()}
}

function replaceCell(table: Table, left: string, right: string): PromptEdit {
  const rows = trimmed(table)
  rows[table.row][table.column] = left + right
  return layOut(table, rows, table.rules, {row: table.row, column: table.column, offset: left.length})
}

/** Types into a cell; `|` starts a new column and `\|` is a plain bar. Null outside a table. */
export function typeInTable(text: string, from: number, to: number, typed: string): PromptEdit | null {
  const table = tableAt(text, from)
  const parts = table && cellParts(text, table, from, to)
  if (!table || !parts) return null
  if (typed === "|" && !parts.left.endsWith("\\")) return addColumn(text, from)
  return replaceCell(table, parts.left + typed, parts.right)
}

/** Backspace: deletes in the cell, then an empty row, column or table, else goes back one cell. */
export function deleteInTable(text: string, from: number, to: number): PromptEdit | null {
  const table = tableAt(text, from)
  const parts = table && cellParts(text, table, from, to)
  if (!table || !parts) return null
  if (from !== to) return replaceCell(table, parts.left, parts.right)
  if (parts.left) return replaceCell(table, [...parts.left].slice(0, -1).join(""), parts.right)
  const {row, column} = table
  const rows = trimmed(table)
  if (rows.flat().every((cell) => !cell)) return {start: table.start, end: table.end, text: "", caret: table.start}
  if (row && rows[row].every((cell) => !cell)) {
    rows.splice(row, 1)
    const last = table.rules.length - 1
    return layOut(table, rows, table.rules, {row: row - 1, column: last, offset: rows[row - 1][last]?.length ?? 0})
  }
  if (table.rules.length > 1 && rows.every((cells) => !cells[column])) {
    const keep = (_: string, index: number) => index !== column
    const next = rows.map((cells) => cells.filter(keep))
    const target = Math.max(0, column - 1)
    return layOut(table, next, table.rules.filter(keep), {row, column: target, offset: next[row][target]?.length ?? 0})
  }
  return moveInTable(text, from, -1) ?? layOut(table, rows, table.rules, {row, column, offset: 0})
}

/** Tab: the next cell (a new row after the last), or the one before. Null outside a table and before the first cell. */
export function moveInTable(text: string, caret: number, step: 1 | -1): PromptEdit | null {
  const table = tableAt(text, caret)
  if (!table) return null
  const rows = trimmed(table)
  const columns = table.rules.length
  const next = table.row * columns + table.column + step
  if (next < 0) return null
  const [row, column] = [Math.floor(next / columns), next % columns]
  if (row === rows.length) rows.push([])
  return layOut(table, rows, table.rules, {row, column, offset: rows[row][column]?.length ?? 0})
}

/** A new line in a table adds a row below; in an empty last row it leaves the table. */
export function addRow(text: string, caret: number): PromptEdit | null {
  const table = tableAt(text, caret)
  if (!table) return null
  const rows = trimmed(table)
  if (table.row && table.row === rows.length - 1 && rows[table.row].every((cell) => !cell)) {
    rows.pop()
    const edit = layOut(table, rows, table.rules, {row: 0, column: 0, offset: 0})
    return {...edit, text: edit.text + "\n\n", caret: edit.start + edit.text.length + 2}
  }
  rows.splice(table.row + 1, 0, [])
  return layOut(table, rows, table.rules, {row: table.row + 1, column: 0, offset: 0})
}

export function addColumn(text: string, caret: number): PromptEdit | null {
  const table = tableAt(text, caret)
  if (!table) return null
  const at = table.column + 1
  const insert = (cells: string[], cell: string) => [...cells.slice(0, at), cell, ...cells.slice(at)]
  return layOut(table, trimmed(table).map((row) => insert(row, "")), insert(table.rules, "-"),
    {row: table.row, column: at, offset: 0})
}

/** Puts a table on its own lines at the selection, with the caret in its first cell. */
export function insertTable(text: string, from: number, to: number, rows: string[][] = [["", ""], ["", ""]]): PromptEdit | null {
  if (!isProse(text, from)) return null
  const lead = from === 0 || text.slice(0, from).endsWith("\n\n") ? "" : text[from - 1] === "\n" ? "\n" : "\n\n"
  const tail = to === text.length || text.startsWith("\n\n", to) ? "" : text[to] === "\n" ? "\n" : "\n\n"
  const rules = Array.from({length: Math.max(...rows.map((row) => row.length))}, () => "-")
  const {text: table, caret} = layOut({start: from + lead.length} as Table, rows, rules, {row: 0, column: 0, offset: 0})
  return {start: from, end: to, text: lead + table + tail, caret}
}

/** The rows of cells copied from a spreadsheet or a web table, else null. */
export function pastedRows(html: string, plain: string): string[][] | null {
  if (!/<table[\s>]/i.test(html)) return null
  const rows = plain.replace(/\r\n?/g, "\n").replace(/\n+$/, "").split("\n")
    .map((row) => row.split("\t").map((cell) => cell.trim().replace(/\|/g, "\\|")))
  return rows.length > 1 && rows[0].length > 1 && rows.every((row) => row.length === rows[0].length) ? rows : null
}
