import {insideFence} from "./prompt-fences"

/** Replace [start, end) with `text`, then put the caret at `caret` (offset in the new text). */
export interface PromptEdit {start: number; end: number; text: string; caret: number}

/** Offsets of the whole lines that [from, to] touches. */
export function linesAround(text: string, from: number, to: number): {start: number; end: number} {
  const end = text.indexOf("\n", to)
  return {start: text.lastIndexOf("\n", from - 1) + 1, end: end === -1 ? text.length : end}
}

/** Lists and tables are plain text inside a code block. */
export const isProse = (text: string, offset: number) => !insideFence(text, linesAround(text, offset, offset).start)
