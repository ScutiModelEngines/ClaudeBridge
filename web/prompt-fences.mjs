// Layout-neutral boundaries let the textarea edit code without reserving lines for Markdown fences.
export const fenceStart = "\u2063";
export const fenceEnd = "\u2064";
const compactFence = /^\u2063([^\u2063\u2064]*)\u2064$/gm;
const markdownFence = /^```[^\n]*(?:\n(?:[^\n]*\n)*?```[^\n]*|(?:\n[\s\S]*)?(?![\s\S]))/gm;

export function toPromptText(markdown) {
  return markdown.replace(markdownFence, block => {
    if (!block.startsWith("```\n") || !block.endsWith("\n```") || block.length < 8) return block;
    return fenceStart + block.slice(4, -4) + fenceEnd;
  });
}

export function toMarkdown(text) {
  return text.replace(compactFence, (_, code) => "```\n" + code + "\n```");
}

export function openingFenceOffset(text, caret) {
  const start = caret - 3;
  if (start < 0 || text.slice(start, caret) !== "```" || (start > 0 && text[start - 1] !== "\n")
      || (caret < text.length && text[caret] !== "\n")) return -1;
  const preceding = text.slice(0, start).replace(compactFence, "");
  if (preceding.lastIndexOf(fenceStart) > preceding.lastIndexOf(fenceEnd)) return -1;
  return (preceding.match(/^```/gm) ?? []).length % 2 === 0 ? start : -1;
}

export function emptyFenceOffset(text, caret) {
  const start = caret - (text[caret - 1] === fenceEnd ? 2 : 1);
  return start >= 0 && text.slice(start, start + 2) === fenceStart + fenceEnd ? start : -1;
}

export function orphanedFenceOffsets(text) {
  const offsets = [];
  for (const match of text.matchAll(/^\u2063[^\u2063\u2064]*\u2064$|[\u2063\u2064]/gm)) {
    if (match[0].length === 1) offsets.push(match.index);
  }
  return offsets.reverse();
}
