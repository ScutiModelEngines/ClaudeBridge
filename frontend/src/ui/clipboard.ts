import {topDialog} from "./dialog-motion"

// Plain HTTP on the LAN has no clipboard API.
export async function copyText(text: string): Promise<void> {
  if (navigator.clipboard && await navigator.clipboard.writeText(text).then(() => true, () => false)) return
  const focused = document.activeElement
  const selection = document.getSelection()
  const {anchorNode, anchorOffset = 0, focusNode, focusOffset = 0} = selection ?? {}
  const field = document.createElement("textarea")
  field.value = text
  field.readOnly = true
  field.style.cssText = "position:fixed;inset:0 auto auto 0;opacity:0"
  // A modal dialog makes everything outside it inert.
  const host = topDialog.value ?? document.body
  host.append(field)
  field.focus({preventScroll: true})
  field.select()
  const copied = document.execCommand("copy")
  field.remove()
  // Cut removes the text only while it is still selected.
  if (anchorNode && focusNode) selection?.setBaseAndExtent(anchorNode, anchorOffset, focusNode, focusOffset)
  if (focused instanceof HTMLElement) focused.focus({preventScroll: true})
  if (!copied) throw new Error("Copy failed")
}

export async function pastedText(): Promise<string> {
  if (!navigator.clipboard) throw new Error("The browser lets a page read the clipboard only over HTTPS. Press Ctrl+V, or use Paste on your phone's keyboard.")
  return navigator.clipboard.readText()
}
