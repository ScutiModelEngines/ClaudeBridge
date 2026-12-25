import type {PromptEdit} from "../lib/prompt-edit"
import {continueList, moveListItems, toggleList} from "../lib/prompt-lists"
import {addColumn, addRow, deleteInTable, insertTable, moveInTable, pastedRows, typeInTable} from "../lib/prompt-table"

export type TextFormat = "bullets" | "numbers" | "table"

// execCommand is the only way to change a textarea that keeps the browser's undo.
function apply(box: HTMLTextAreaElement, edit: PromptEdit | null): boolean {
  if (!edit) return false
  box.setSelectionRange(edit.start, edit.end)
  const done = edit.text ? document.execCommand?.("insertText", false, edit.text)
    : edit.start === edit.end || document.execCommand?.("delete")
  if (!done) {
    box.setRangeText(edit.text, edit.start, edit.end, "end")
    box.dispatchEvent(new InputEvent("input", {bubbles: true}))
  }
  box.setSelectionRange(edit.caret, edit.caret)
  return true
}

/** Lists and tables of a Markdown textarea. Each handler prevents the default of what it handled. */
export function formatText(box: HTMLTextAreaElement, format: TextFormat) {
  const {value, selectionStart: from, selectionEnd: to} = box
  box.focus()
  apply(box, format === "table" ? addColumn(value, from) ?? insertTable(value, from, to)
    : toggleList(value, from, to, format === "numbers"))
}

export function onFormatKey(event: KeyboardEvent) {
  if (event.defaultPrevented || event.isComposing || event.ctrlKey || event.metaKey || event.altKey) return
  const box = event.target as HTMLTextAreaElement
  const {value, selectionStart: from, selectionEnd: to} = box
  const step = event.shiftKey ? -1 : 1
  const edit = event.key === "Tab" ? moveInTable(value, to, step) ?? moveListItems(value, from, to, step)
    : event.key === "Enter" && event.shiftKey ? addRow(value, to) ?? continueList(value, from, to) : null
  if (apply(box, edit)) event.preventDefault()
}

export function onFormatInput(event: InputEvent) {
  if (event.defaultPrevented || event.isComposing || !event.cancelable) return
  const box = event.target as HTMLTextAreaElement
  const {value, selectionStart: from, selectionEnd: to} = box
  const edit = event.inputType === "insertText" && event.data ? typeInTable(value, from, to, event.data)
    : event.inputType === "deleteContentBackward" ? deleteInTable(value, from, to) : null
  if (apply(box, edit)) event.preventDefault()
}

export function onFormatPaste(event: ClipboardEvent) {
  const data = event.clipboardData
  const rows = data && pastedRows(data.getData("text/html"), data.getData("text/plain"))
  if (!rows) return
  const box = event.target as HTMLTextAreaElement
  if (apply(box, insertTable(box.value, box.selectionStart, box.selectionEnd, rows))) event.preventDefault()
}
