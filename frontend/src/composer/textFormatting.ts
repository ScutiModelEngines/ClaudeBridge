import type {PromptEdit} from "../lib/prompt-edit"
import {continueList, moveListItems, toggleList} from "../lib/prompt-lists"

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

export function formatList(box: HTMLTextAreaElement, numbered: boolean) {
  box.focus()
  apply(box, toggleList(box.value, box.selectionStart, box.selectionEnd, numbered))
}

/** Tab and Shift+Enter in a list. */
export function onListKey(event: KeyboardEvent) {
  if (event.defaultPrevented || event.isComposing || event.ctrlKey || event.metaKey || event.altKey) return
  const box = event.target as HTMLTextAreaElement
  const {value, selectionStart: from, selectionEnd: to} = box
  const edit = event.key === "Tab" ? moveListItems(value, from, to, event.shiftKey ? -1 : 1)
    : event.key === "Enter" && event.shiftKey ? continueList(value, from, to) : null
  if (apply(box, edit)) event.preventDefault()
}
