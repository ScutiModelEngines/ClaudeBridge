import {fenceEnd, fenceStart, toMarkdown, toPromptText} from "../../lib/prompt-fences"
import type {PromptField} from "../../composer/prompt-field"
import type {Command} from "./menu-item"

type Field = HTMLInputElement | HTMLTextAreaElement | PromptField

export const copy = (text: string) => navigator.clipboard.writeText(text)
const editable = (node: Field) => !node.disabled && !node.readOnly
const typed = (node: Field, inputType: string, data: string | null) =>
  node.dispatchEvent(new InputEvent("input", {bubbles: true, inputType, data}))

function insertionCaret(text: string, caret: number): number {
  if (text[caret] === fenceStart) return caret + 1
  if (text[caret - 1] === fenceEnd) return caret - 1
  return caret
}

export function promptCommands(prompt: PromptField, stillSame: () => boolean): Command[] {
  const start = prompt.selectionStart
  const end = prompt.selectionEnd
  const draft = prompt.value
  const selected = toMarkdown(draft.slice(start, end)).replace(/[\u2063\u2064]/g, "")
  const replace = (text: string, inputType: string) => {
    // A clipboard permission prompt can outlive the draft or the selection.
    if (!editable(prompt) || !stillSame() || prompt.value !== draft
      || prompt.selectionStart !== start || prompt.selectionEnd !== end) return
    const from = start === end ? insertionCaret(draft, start) : start
    prompt.setRangeText(text, from, start === end ? from : end, "end")
    typed(prompt, inputType, text || null)
  }
  return [
    ["Cut", async () => { await copy(selected); replace("", "deleteByCut") }, !editable(prompt) || !selected],
    ["Copy", () => copy(selected), !selected],
    ["Paste", async () => {
      const text = await navigator.clipboard.readText()
      if (text) replace(text.replace(/\r\n?/g, "\n"), "insertFromPaste")
    }, !editable(prompt)],
    ["Select all", () => { prompt.focus(); prompt.select() }],
  ]
}

export function fieldCommands(field: Field): Command[] {
  const ranged = typeof field.selectionStart === "number"
  const start = field.selectionStart ?? 0
  const end = field.selectionEnd ?? 0
  const selected = ranged ? field.value.slice(start, end) : ""
  return [
    ["Cut", async () => {
      await copy(selected)
      if (!editable(field)) return
      field.setRangeText("", start, end, "start")
      typed(field, "deleteByCut", null)
    }, !ranged || !editable(field) || !selected],
    ["Copy", () => copy(selected), !selected],
    ["Paste", async () => {
      const text = await navigator.clipboard.readText()
      if (!text || !editable(field)) return
      if (ranged) field.setRangeText(text, start, end, "end")
      else field.value += text
      typed(field, "insertFromPaste", text)
    }, !editable(field)],
    ["Select all", () => { field.focus(); field.select() }],
  ]
}

export async function pasteIntoPrompt(prompt: PromptField) {
  const text = await navigator.clipboard.readText()
  if (!text || prompt.disabled) return
  prompt.focus()
  prompt.setRangeText(toPromptText(text.replace(/\r\n?/g, "\n")), prompt.selectionStart, prompt.selectionEnd, "end")
  typed(prompt, "insertFromPaste", text)
}
