import {nextTick} from "vue"
import {toPromptText} from "../lib/prompt-fences"
import type {PromptField} from "./prompt-field"

export interface InsertionTarget {input: () => PromptField | undefined}

/** Puts a Markdown template at the caret (or over the selected text) as one edit, then leaves the caret after it. Never submits. */
export async function insertPrompt(target: InsertionTarget | undefined, markdown: string, saved?: {start: number; end: number} | null): Promise<boolean> {
  const box = target?.input()
  if (!box) return false
  const text = toPromptText(markdown.replace(/\r\n?/g, "\n"))
  const start = Math.max(0, Math.min(saved?.start ?? box.selectionStart, box.value.length))
  const end = Math.max(start, Math.min(saved?.end ?? box.selectionEnd, box.value.length))
  await nextTick()
  box.focus({preventScroll: true})
  box.setRangeText(text, start, end, "end")
  box.setSelectionRange(start + text.length, start + text.length)
  box.dispatchEvent(new InputEvent("input", {bubbles: true}))
  await nextTick()
  return true
}
