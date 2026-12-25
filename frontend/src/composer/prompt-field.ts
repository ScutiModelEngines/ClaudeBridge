import {bodyStart} from "../lib/prompt-lists"
import {drawBlock, toBlocks} from "./prompt-blocks"

interface State {text: string; start: number; end: number}

const graphemes = new Intl.Segmenter()
const UNDO_LIMIT = 200
const TYPING_PAUSE = 1000

/**
 * A text box that can style each line. It has the members of a textarea that the app uses, and holds plain text.
 * Every edit changes the text and then draws it, so the page never edits its own elements, except while an
 * input method composes a word.
 */
export class PromptField extends HTMLElement {
  static formAssociated = true // for its <label>

  #text = ""
  #start = 0
  #end = 0
  #drawn: {key: string; node: HTMLElement}[] = []
  #composing = false
  #notifying = false
  #undo: State[] = []
  #redo: State[] = []
  #typedAt = 0

  connectedCallback() {
    if (!this.hasAttribute("contenteditable")) this.disabled = false
    this.setAttribute("role", "textbox")
    this.setAttribute("aria-multiline", "true")
    // Added after the listeners of the template, which may move the caret first or cancel.
    this.addEventListener("beforeinput", this.#onBeforeInput)
    this.addEventListener("input", this.#onNativeInput, true)
    this.addEventListener("keydown", this.#onKeydown)
    this.addEventListener("compositionstart", this.#onComposition)
    this.addEventListener("compositionend", this.#onComposition, true)
    document.addEventListener("selectionchange", this.#onSelection)
    this.#draw()
  }
  disconnectedCallback() {
    document.removeEventListener("selectionchange", this.#onSelection)
  }

  get value() { return this.#text }
  set value(text: string) {
    this.#undo = []
    this.#redo = []
    this.#set({text, start: text.length, end: text.length})
  }
  get disabled() { return this.getAttribute("contenteditable") === "false" }
  set disabled(value: boolean) {
    this.setAttribute("contenteditable", value ? "false" : "plaintext-only")
    this.setAttribute("aria-disabled", String(value))
    if (value) this.removeAttribute("tabindex")
    else this.tabIndex = 0
  }
  get readOnly() { return false }
  get selectionStart() { this.#readSelection(); return this.#start }
  get selectionEnd() { this.#readSelection(); return this.#end }

  setSelectionRange(start: number, end: number) {
    this.#start = Math.min(start, end, this.#text.length)
    this.#end = Math.min(end, this.#text.length)
    this.#showSelection()
  }
  select() { this.setSelectionRange(0, this.#text.length) }
  focus(options?: FocusOptions) {
    this.#readSelection()
    super.focus(options)
    this.#showSelection()
  }
  setRangeText(text: string, start: number, end: number, mode: "start" | "end" | "preserve" = "preserve") {
    this.#record()
    const move = (at: number) => at <= start ? at : at >= end ? at + text.length - (end - start) : start
    const [from, to] = mode === "preserve" ? [move(this.selectionStart), move(this.selectionEnd)]
      : Array<number>(2).fill(mode === "end" ? start + text.length : start)
    this.#set({text: this.#text.slice(0, start) + text + this.#text.slice(end), start: from, end: to})
  }

  #set({text, start, end}: State) {
    this.#text = text
    this.#start = start
    this.#end = end
    this.#draw()
    this.#showSelection()
  }
  #state(): State { return {text: this.#text, start: this.selectionStart, end: this.selectionEnd} }
  // What a listener changes in answer to an edit belongs to that edit.
  #record(typing = false) {
    const now = Date.now()
    const joins = typing && now - this.#typedAt < TYPING_PAUSE
    this.#typedAt = typing ? now : 0
    if (this.#notifying || joins) return
    this.#undo = [...this.#undo.slice(1 - UNDO_LIMIT), this.#state()]
    this.#redo = []
  }
  #travel(from: State[], to: State[], inputType: string) {
    const state = from.pop()
    if (!state) return
    to.push(this.#state())
    this.#typedAt = 0
    this.#set(state)
    this.#notify(inputType, null)
  }
  #notify(inputType: string, data: string | null) {
    this.#notifying = true
    this.dispatchEvent(new InputEvent("input", {bubbles: true, inputType, data}))
    this.#notifying = false
    this.#reveal()
  }

  #draw() {
    if (this.#composing) return
    const blocks = toBlocks(this.#text).map((block) => ({block, key: [block.kind, block.level, block.text].join()}))
    const old = this.#drawn
    const same = (from: number, to: number) => old[from]?.key === blocks[to]?.key
    let head = 0
    while (head < Math.min(old.length, blocks.length) && same(head, head)) head++
    let tail = 0
    while (tail < Math.min(old.length, blocks.length) - head && same(old.length - 1 - tail, blocks.length - 1 - tail)) tail++
    const fresh = blocks.slice(head, blocks.length - tail).map(({block, key}) => ({key, node: drawBlock(block)}))
    const after = old[old.length - tail]?.node ?? null
    old.slice(head, old.length - tail).forEach(({node}) => node.remove())
    fresh.forEach(({node}) => this.insertBefore(node, after))
    this.#drawn = [...old.slice(0, head), ...fresh, ...old.slice(old.length - tail)]
    this.toggleAttribute("data-empty", !this.#text)
  }

  #offset(node: Node, offset: number): number {
    let at = 0
    for (const [index, block] of [...this.childNodes].entries()) {
      if (node === this ? index === offset : block.contains(node)) {
        if (node === this) return at
        const range = document.createRange()
        range.setStart(block, 0)
        range.setEnd(node, offset)
        return at + range.toString().length
      }
      at += block.textContent!.length + 1
    }
    return Math.max(0, at - 1)
  }
  #point(offset: number): [Node, number] {
    let left = offset
    const block = this.#drawn.find(({node}) => {
      if (left <= node.textContent!.length) return true
      left -= node.textContent!.length + 1
      return false
    })?.node
    if (!block) return [this, 0]
    const lead = block.querySelector(".item-lead")
    const walker = document.createTreeWalker(block, NodeFilter.SHOW_TEXT)
    while (walker.nextNode()) {
      const {length} = walker.currentNode as Text
      // The end of a list mark is the start of the text after it.
      if (left < length || (left === length && !lead?.contains(walker.currentNode))) return [walker.currentNode, left]
      left -= length
    }
    return [block, lead ? 1 : 0]
  }
  #readSelection() {
    const selection = document.getSelection()
    if (this.#composing || document.activeElement !== this || !selection?.anchorNode || !selection.focusNode
      || !this.contains(selection.anchorNode) || !this.contains(selection.focusNode)) return
    const ends = [this.#offset(selection.anchorNode, selection.anchorOffset), this.#offset(selection.focusNode, selection.focusOffset)]
    this.#start = Math.min(...ends)
    this.#end = Math.max(...ends)
    // The caret cannot stand before a list mark.
    if (ends[0] !== ends[1]) return
    this.#start = this.#end = Math.max(ends[0], bodyStart(this.#text, ends[0]))
    if (this.#start !== ends[0]) this.#showSelection()
  }
  #showSelection() {
    if (this.#composing || document.activeElement !== this) return
    document.getSelection()?.setBaseAndExtent(...this.#point(this.#start), ...this.#point(this.#end))
  }
  #reveal() {
    const selection = document.getSelection()
    if (document.activeElement !== this || !selection?.rangeCount) return
    const block = this.#drawn.find(({node}) => node.contains(selection.focusNode))?.node
    const caret = selection.getRangeAt(0).getClientRects?.()[0] ?? block?.getBoundingClientRect()
    if (!caret) return
    for (const box of [this, this.closest(".prompt-editor")]) {
      const {top, bottom} = box?.getBoundingClientRect() ?? caret
      if (box) box.scrollTop += Math.min(0, caret.top - top - 6) + Math.max(0, caret.bottom - bottom + 6)
    }
  }
  #onSelection = () => this.#readSelection()

  #target(event: InputEvent): [number, number] {
    const range = event.getTargetRanges()[0]
    return range ? [this.#offset(range.startContainer, range.startOffset), this.#offset(range.endContainer, range.endOffset)]
      : [this.selectionStart, this.selectionEnd]
  }
  #deleted(event: InputEvent): [number, number] {
    const [start, end] = [this.selectionStart, this.selectionEnd]
    if (event.inputType === "deleteByDrag") return this.#target(event)
    if (start !== end) return [start, end]
    if (event.inputType === "deleteContentBackward") {
      const last = [...graphemes.segment(this.#text.slice(Math.max(0, start - 64), start))].pop()
      return [start - (last?.segment.length ?? 0), start]
    }
    if (event.inputType === "deleteContentForward") {
      const [next] = graphemes.segment(this.#text.slice(start, start + 64))
      return [start, start + (next?.segment.length ?? 0)]
    }
    // Chrome gives an empty target range for a word or a line, so the selection finds it.
    const way = /(Word|Line)(Backward|Forward)$/.exec(event.inputType)
    if (!way) return this.#target(event)
    document.getSelection()!.modify("extend", way[2].toLowerCase(), way[1] === "Word" ? "word" : "lineboundary")
    const range: [number, number] = [this.selectionStart, this.selectionEnd]
    this.setSelectionRange(start, start) // where an undo puts the caret back
    return range
  }
  #onBeforeInput = (event: InputEvent) => {
    if (event.defaultPrevented || event.isComposing || !event.cancelable) return
    event.preventDefault()
    const {inputType} = event
    if (inputType === "historyUndo") return this.#travel(this.#undo, this.#redo, inputType)
    if (inputType === "historyRedo") return this.#travel(this.#redo, this.#undo, inputType)
    const data = /^insert(LineBreak|Paragraph)$/.test(inputType) ? "\n"
      : inputType.startsWith("insert") ? (event.data ?? event.dataTransfer?.getData("text/plain") ?? "").replace(/\r\n?/g, "\n") : ""
    const [start, end] = inputType.startsWith("delete") ? this.#deleted(event)
      : /^insert(ReplacementText|FromDrop)$/.test(inputType) ? this.#target(event) : [this.selectionStart, this.selectionEnd]
    if (!data && start === end) return
    this.#record(inputType === "insertText" && start === end && !/\s/.test(data))
    const caret = start + data.length
    this.#set({text: this.#text.slice(0, start) + data + this.#text.slice(end), start: caret, end: caret})
    this.#notify(inputType, data || null)
  }
  // Only an input method, or an edit that cannot be cancelled, changes the elements itself.
  #onNativeInput = (event: Event) => {
    if (!event.isTrusted) return
    if (!this.#composing) this.#record()
    const {anchorNode, anchorOffset} = document.getSelection()!
    this.#text = [...this.childNodes].map((node) => node.textContent).join("\n")
    if (anchorNode && this.contains(anchorNode)) this.#start = this.#end = this.#offset(anchorNode, anchorOffset)
    this.toggleAttribute("data-empty", !this.#text)
    if (!this.#composing) this.#redraw()
  }
  #redraw() {
    this.replaceChildren()
    this.#drawn = []
    this.#draw()
    this.#showSelection()
  }
  #onComposition = (event: Event) => {
    if (event.type === "compositionstart") {
      this.#record()
      this.#composing = true
    } else {
      this.#composing = false
      this.#redraw()
    }
  }
  #onKeydown = (event: KeyboardEvent) => {
    if (event.defaultPrevented || event.altKey || !(event.ctrlKey || event.metaKey)) return
    const key = event.key.toLowerCase()
    const redo = key === "y" || (key === "z" && event.shiftKey)
    if (!redo && key !== "z") return
    event.preventDefault()
    if (redo) this.#travel(this.#redo, this.#undo, "historyRedo")
    else this.#travel(this.#undo, this.#redo, "historyUndo")
  }
}
customElements.define("prompt-field", PromptField)
