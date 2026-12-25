import type {PromptEdit} from "../lib/prompt-edit"
import {beforeItem, continueList, moveListItems, removeMark, toggleList} from "../lib/prompt-lists"
import type {PromptField} from "./prompt-field"

function apply(box: PromptField, edit: PromptEdit | null): boolean {
  if (!edit) return false
  box.setRangeText(edit.text, edit.start, edit.end, "end")
  box.setSelectionRange(edit.caret, edit.caret)
  box.dispatchEvent(new InputEvent("input", {bubbles: true}))
  return true
}

export function formatList(box: PromptField, numbered: boolean) {
  box.focus()
  apply(box, toggleList(box.value, box.selectionStart, box.selectionEnd, numbered))
}

/** Tab, Shift+Enter, Backspace and Arrow Left in a list. */
export function onListKey(event: KeyboardEvent) {
  if (event.defaultPrevented || event.isComposing || event.metaKey || event.altKey) return
  const box = event.target as PromptField
  const {value, selectionStart: from, selectionEnd: to} = box
  if (event.key === "ArrowLeft" && !event.shiftKey && from === to) {
    const caret = beforeItem(value, from)
    if (caret === null) return
    event.preventDefault()
    box.setSelectionRange(caret, caret)
  }
  if (event.ctrlKey) return
  const edit = event.key === "Tab" ? moveListItems(value, from, to, event.shiftKey ? -1 : 1)
    : event.key === "Enter" && event.shiftKey ? continueList(value, from, to)
    : event.key === "Backspace" && from === to ? removeMark(value, from) : null
  if (apply(box, edit)) event.preventDefault()
}
