const field = "textarea, [contenteditable], input:not([type=checkbox], [type=radio], [type=range], [type=file])"
const moves = ["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight", "Home", "End", "PageUp", "PageDown"]
// style.css outlines these also after a press: Enter runs the focused button.
const confirming = ":is(#confirm-action, #end-session) .dialog-actions button"

let lit: Element | null = null // the outlined element: styled as hovered through [data-lit]

// The sliding highlights follow the pointer, so the outlined element gets the events of a pointer that enters or leaves it.
const send = (node: Element, type: string, bubbles: boolean, relatedTarget: Element | null = null) =>
  node.dispatchEvent(new PointerEvent(type, {bubbles, relatedTarget, pointerType: "mouse"}))
function point(node: Element) {
  send(node, "pointerover", true)
  send(node, "pointermove", true)
}
function light(next: Element | null) {
  if (next === lit) return
  const last = lit
  lit = next
  if (last) {
    delete (last as HTMLElement).dataset.lit
    const to = next ?? [...document.querySelectorAll(":hover")].pop() ?? null
    send(last, "pointerout", true, to)
    for (let node: Element | null = last; node && !node.contains(to); node = node.parentElement) send(node, "pointerleave", false, to)
  }
  if (!next) return
  (next as HTMLElement).dataset.lit = ""
  send(next, "pointerenter", false)
  point(next)
}
function update() {
  const node = document.activeElement
  const outlined = node && node !== document.body && (node.matches(confirming)
    || (!("press" in document.documentElement.dataset) && node.matches(":focus-visible")))
  light(outlined ? node : null)
}

// style.css hides the focus outline while <html data-press> is set: from a press until the keyboard moves the focus.
export function trackPressFocus() {
  const root = document.documentElement
  document.addEventListener("pointerdown", () => { root.dataset.press = ""; update() }, true)
  document.addEventListener("keydown", ({key, target}) => {
    if (key !== "Tab" && !(moves.includes(key) && !(target as Element).closest?.(field))) return
    delete root.dataset.press
    update()
  }, true)
  document.addEventListener("focusin", update)
  document.addEventListener("focusout", () => setTimeout(update))
  // The mouse moved a sliding highlight away and left: it returns to the outlined element.
  document.addEventListener("pointerout", ({isTrusted, target}) => {
    const row = lit?.parentElement
    if (isTrusted && row?.contains(target as Node)) setTimeout(() => { if (lit?.parentElement === row && !row.matches(":hover")) point(lit!) })
  })
}
