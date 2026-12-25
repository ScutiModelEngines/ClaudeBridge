import {fenceEnd, fenceStart} from "./prompt-fences"

/** Rows of cell text, the heading first. `rules` keeps the alignment marks of the columns. */
export interface Table {rows: string[][]; rules: string[]}
export type PromptPart = {kind: "text"; text: string} | ({kind: "table"} & Table)

const isRow = (line: string) => /^\|.*\|[ \t]*$/.test(line)

// A bar after a backslash is part of its cell.
function cellsOf(line: string): string[] {
  const cells: string[] = []
  let open = false
  for (const part of line.trim().slice(1, -1).split("|")) {
    if (open) cells[cells.length - 1] += "|" + part
    else cells.push(part)
    open = part.endsWith("\\")
  }
  return cells.map((cell) => cell.trim().replace(/\\\|/g, "|"))
}

function startsTable(first: string, second: string | undefined): boolean {
  if (second === undefined || !isRow(first) || !isRow(second)) return false
  const rules = cellsOf(second)
  return rules.length === cellsOf(first).length && rules.every((cell) => /^:?-+:?$/.test(cell))
}

/** Splits the text at its tables. There is text, maybe empty, before and after every table. */
export function toParts(text: string): PromptPart[] {
  const lines = text.split("\n")
  const parts: PromptPart[] = []
  let plain: string[] = []
  let fenced = false
  const flush = (last: boolean) => {
    // The blank lines beside a table belong to the Markdown, not to the text.
    if (parts.length && plain.length > 0 && plain[0] === "") plain.shift()
    if (!last && plain.length > 0 && plain[plain.length - 1] === "") plain.pop()
    parts.push({kind: "text", text: plain.join("\n")})
    plain = []
  }
  for (let at = 0; at < lines.length; at++) {
    const line = lines[at]
    if (fenced || !startsTable(line, lines[at + 1])) {
      if (line.startsWith("```")) fenced = !fenced
      if (line.includes(fenceStart)) fenced = true
      if (line.includes(fenceEnd)) fenced = false
      plain.push(line)
      continue
    }
    flush(false)
    const rules = cellsOf(lines[++at])
    const rows = [cellsOf(line)]
    while (at + 1 < lines.length && isRow(lines[at + 1])) {
      const cells = cellsOf(lines[++at])
      rows.push(rules.map((_, column) => cells[column] ?? ""))
    }
    parts.push({kind: "table", rows, rules})
  }
  flush(true)
  return parts
}

export function toText(parts: PromptPart[]): string {
  const line = (cells: string[]) => "| " + cells.join(" | ") + " |"
  return parts.map((part) => part.kind === "text" ? part.text
    : [part.rows[0], part.rules, ...part.rows.slice(1)]
      .map((cells, at) => line(at === 1 ? cells : cells.map((cell) => cell.trim().replace(/\|/g, "\\|")))).join("\n"))
    .filter(Boolean).join("\n\n")
}

const insertAt = <T>(list: T[], at: number, item: T) => [...list.slice(0, at), item, ...list.slice(at)]
const without = <T>(list: T[], at: number) => list.filter((_, index) => index !== at)

export const emptyTable = (columns: number, rows: number): Table =>
  ({rows: Array.from({length: rows}, () => Array<string>(columns).fill("")), rules: Array<string>(columns).fill("---")})
export const addRow = ({rows, rules}: Table, at: number): Table => ({rows: insertAt(rows, at, rules.map(() => "")), rules})
export const addColumn = ({rows, rules}: Table, at: number): Table =>
  ({rows: rows.map((row) => insertAt(row, at, "")), rules: insertAt(rules, at, "---")})
export const deleteRow = ({rows, rules}: Table, at: number): Table => ({rows: without(rows, at), rules})
export const deleteColumn = ({rows, rules}: Table, at: number): Table =>
  ({rows: rows.map((row) => without(row, at)), rules: without(rules, at)})

/** Writes copied cells from (row, column) on; the table grows to hold them. */
export function fillCells(table: Table, row: number, column: number, cells: string[][]): Table {
  let next = table
  while (next.rows.length < row + cells.length) next = addRow(next, next.rows.length)
  while (next.rules.length < column + cells[0].length) next = addColumn(next, next.rules.length)
  return {...next, rows: next.rows.map((old, at) => old.map((cell, index) => cells[at - row]?.[index - column] ?? cell))}
}

/** The cells copied from a spreadsheet or a web table, else null. */
export function copiedCells(data: DataTransfer | null): string[][] | null {
  if (!data || !/<table[\s>]/i.test(data.getData("text/html"))) return null
  const rows = data.getData("text/plain").replace(/\r\n?/g, "\n").replace(/\n+$/, "").split("\n")
    .map((row) => row.split("\t").map((cell) => cell.trim()))
  return rows.length * rows[0].length > 1 && rows.every((row) => row.length === rows[0].length) ? rows : null
}
