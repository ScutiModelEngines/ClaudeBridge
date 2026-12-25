import {fenceStart} from "../lib/prompt-fences"
import {itemLead, itemLevels} from "../lib/prompt-lists"

/** One line of text, or one whole code block. Blocks are joined by a line break. */
export interface Block {kind: "line" | "item" | "code"; text: string; level: number}

const fence = /\u2063[^\u2063\u2064]*\u2064$|```[^\n]*(?:\n(?:[^\n]*\n)*?```[^\n]*|(?:\n[\s\S]*)?(?![\s\S]))/my
const tokens = /(^\/[\w:-]+)|(@[^\s@]+)|(`[^`\n]+`)|(\*\*[^*\n]+\*\*)|(\*[^*\s][^*\n]*\*)/g
const tokenClass = ["chip command", "chip mention", "tok-code", "tok-bold", "tok-italic"]

export function toBlocks(text: string): Block[] {
  const blocks: Block[] = []
  let items: Block[] = []
  const endList = () => {
    itemLevels(items.map((item) => item.text)).forEach((level, index) => { items[index].level = level })
    items = []
  }
  for (let at = 0; at <= text.length;) {
    fence.lastIndex = at
    const code = fence.exec(text)?.[0]
    const end = text.indexOf("\n", at)
    const block: Block = {kind: "line", level: 0, text: code ?? text.slice(at, end === -1 ? text.length : end)}
    if (code) block.kind = "code"
    else if (itemLead(block.text)) {
      block.kind = "item"
      items.push(block)
    }
    if (block.kind !== "item") endList()
    blocks.push(block)
    at += block.text.length + 1
  }
  endList()
  return blocks
}

function span(className: string, text: string): HTMLElement {
  const node = document.createElement("span")
  node.className = className
  node.textContent = text
  return node
}

function inline(text: string): Node[] {
  const nodes: Node[] = []
  let last = 0
  for (const match of text.matchAll(tokens)) {
    if (match.index > last) nodes.push(document.createTextNode(text.slice(last, match.index)))
    nodes.push(span(tokenClass[match.findIndex((part, i) => i > 0 && part !== undefined) - 1], match[0]))
    last = match.index + match[0].length
  }
  if (last < text.length) nodes.push(document.createTextNode(text.slice(last)))
  return nodes
}

/** The element of a block. Its textContent is always the text of the block. */
export function drawBlock({kind, text, level}: Block): HTMLElement {
  const block = document.createElement("div")
  block.className = "prompt-" + kind
  const lead = kind === "item" ? itemLead(text) : ""
  const body = text.slice(lead.length)
  if (lead) {
    const mark = lead.trim()
    const box = span("item-lead", "")
    const space = lead.indexOf(mark)
    box.append(span("item-space", lead.slice(0, space)), span(/\d/.test(mark) ? "item-number" : "item-bullet", mark), lead.slice(space + mark.length))
    block.append(box)
    block.style.setProperty("--level", String(level))
  }
  if (kind !== "code") block.append(...inline(body))
  else if (text.startsWith(fenceStart)) block.append(text)
  else {
    // The Markdown marks of a pasted block stay readable.
    text.split(/(?<=\n)/).forEach((line, index) => block.append(!index || line.startsWith("```") ? span("fence-mark", line) : line))
  }
  if (!body || body.endsWith("\n")) block.append(document.createElement("br")) // gives an empty line its height
  return block
}
