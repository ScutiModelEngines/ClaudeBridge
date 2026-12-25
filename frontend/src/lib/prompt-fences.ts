// Layout-neutral boundaries let the textarea edit code without reserving lines for Markdown fences.
export const fenceStart = "⁣";
export const fenceEnd = "⁤";
const compactFence = /^⁣([^⁣⁤]*)⁤$/gm;
const markdownFence = /^```[^\n]*(?:\n(?:[^\n]*\n)*?```[^\n]*|(?:\n[\s\S]*)?(?![\s\S]))/gm;

export function toPromptText(markdown: string): string {
  return markdown.replace(markdownFence, block => {
    if (!block.startsWith("```\n") || !block.endsWith("\n```") || block.length < 8) return block;
    return fenceStart + block.slice(4, -4) + fenceEnd;
  });
}

export function toMarkdown(text: string): string {
  return text.replace(compactFence, (_, code: string) => "```\n" + code + "\n```");
}

export function insideFence(text: string, offset: number): boolean {
  const preceding = text.slice(0, offset).replace(compactFence, "");
  return preceding.lastIndexOf(fenceStart) > preceding.lastIndexOf(fenceEnd)
    || (preceding.match(/^```/gm) ?? []).length % 2 !== 0;
}

export function openingFenceOffset(text: string, caret: number): number {
  const start = caret - 3;
  if (start < 0 || text.slice(start, caret) !== "```" || (start > 0 && text[start - 1] !== "\n")
      || (caret < text.length && text[caret] !== "\n")) return -1;
  return insideFence(text, start) ? -1 : start;
}

export function emptyFenceOffset(text: string, caret: number): number {
  const start = caret - (text[caret - 1] === fenceEnd ? 2 : 1);
  return start >= 0 && text.slice(start, start + 2) === fenceStart + fenceEnd ? start : -1;
}

export function orphanedFenceOffsets(text: string): number[] {
  const offsets: number[] = [];
  for (const match of text.matchAll(/^⁣[^⁣⁤]*⁤$|[⁣⁤]/gm)) {
    if (match.index !== undefined && match[0].length === 1) offsets.push(match.index);
  }
  return offsets.reverse();
}
