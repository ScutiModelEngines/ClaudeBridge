import {h, type VNodeChild} from "vue"
import {fenceStart} from "../lib/prompt-fences"

const tokens = /(^\u2063[^\u2063\u2064]*\u2064$|^```[^\n]*(?:\n(?:[^\n]*\n)*?```[^\n]*|(?:\n[\s\S]*)?(?![\s\S])))|(^[ \t]*(?:[-*+]|\d{1,9}[.)])[ \t])|(^\/[\w:-]+)|(@[^\s@]+)|(`[^`\n]+`)|(\*\*[^*\n]+\*\*)|(\*[^*\s][^*\n]*\*)/gm
const tokenClass = ["tok-fence", "tok-item", "chip command", "chip mention", "tok-code", "tok-bold", "tok-italic"]

// Reserves space for the hidden fence delimiters so the mirror lines up with the textarea caret.
function fenceChildren(match: string): VNodeChild[] {
  const lines = match.split("\n")
  const closed = lines.length > 1 && /^```/.test(lines[lines.length - 1])
  const children: VNodeChild[] = []
  lines.forEach((line, i) => {
    if (i) children.push("\n")
    if (i === 0 || (closed && i === lines.length - 1)) {
      const delimiter = line.match(/^`+/)![0]
      children.push(h("span", {class: "fence-mark"}, delimiter), line.slice(delimiter.length))
    } else children.push(line)
  })
  if (match.endsWith("\n")) children.push("\u200b")
  return children
}

function itemChildren(match: string): VNodeChild[] {
  const mark = match.trim()
  const at = match.indexOf(mark)
  return [match.slice(0, at), h("span", {class: /\d/.test(mark) ? "tok-number" : "tok-bullet"}, mark), match.slice(at + mark.length)]
}

// Paints behind the transparent textarea: colour and background only, never the width of a letter.
export function MirrorText(props: {text: string; suffix?: string}) {
  const {text, suffix} = props
  const nodes: VNodeChild[] = []
  let last = 0
  let afterFence = false
  for (const match of text.matchAll(tokens)) {
    // The block already starts the next line, so skip its closing line break.
    const start = last + Number(afterFence)
    if (match.index > start) nodes.push(text.slice(start, match.index))
    const kind = match.findIndex((part, i) => i > 0 && part !== undefined) - 1
    let content: VNodeChild[]
    if (match[0].startsWith(fenceStart)) {
      const code = match[0].slice(1, -1)
      content = [code && !code.endsWith("\n") ? code : code + "\u200b"]
    } else content = kind === 0 ? fenceChildren(match[0]) : kind === 1 ? itemChildren(match[0]) : [match[0]]
    nodes.push(h("span", {class: tokenClass[kind]}, content))
    last = match.index + match[0].length
    afterFence = kind === 0
  }
  // The zero-width space keeps a trailing newline's line.
  if (!afterFence || last < text.length) nodes.push(text.slice(last + Number(afterFence)) + "\u200b")
  if (suffix) nodes.push(h("span", {class: "prompt-suggestion"}, suffix))
  return nodes
}
MirrorText.props = ["text", "suffix"]
