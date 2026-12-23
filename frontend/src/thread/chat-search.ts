export const textBlock = "p, li, pre, td, th, h1, h2, h3, h4, h5, h6, summary, .diff-row, .card-toggle";
const searchContent = ".message-markdown, .thinking-block, .activity";

export function findMatches(history: HTMLElement, query: string): Range[] {
  const pattern = new RegExp(query.replace(/[.*+?^$(){}|[\]\\]/g, "\\$&"), "giu");
  const walker = document.createTreeWalker(history, NodeFilter.SHOW_TEXT);
  const matches: Range[] = [];
  let block: Element | undefined;
  let nodes: {node: Text; offset: number}[] = [];
  let chunks: string[] = [];
  let length = 0;

  function scanBlock() {
    let start = 0;
    let end = 0;
    for (const match of chunks.join("").matchAll(pattern)) {
      const stop = match.index! + match[0].length;
      while (nodes[start + 1]?.offset <= match.index!) start++;
      end = Math.max(start, end);
      while (nodes[end + 1]?.offset < stop) end++;
      const range = new Range();
      range.setStart(nodes[start].node, match.index! - nodes[start].offset);
      range.setEnd(nodes[end].node, stop - nodes[end].offset);
      matches.push(range);
    }
  }

  for (let node = walker.nextNode() as Text | null; node; node = walker.nextNode() as Text | null) {
    const parent = node.parentElement!;
    if (!node.length || !parent.closest(searchContent)
      || parent.closest(".sr-only, .card-status, .diff-row > span")) continue;
    const nextBlock = parent.closest(textBlock) ?? parent;
    if (nextBlock !== block) {
      scanBlock();
      block = nextBlock;
      nodes = [];
      chunks = [];
      length = 0;
    }
    nodes.push({node, offset: length});
    chunks.push(node.data);
    length += node.length;
  }
  scanBlock();
  return matches;
}

// Opens the folds and cards around a match and scrolls it to the middle of the thread.
export function revealMatch(range: Range, thread: HTMLElement, history: HTMLElement) {
  const element = range.startContainer.parentElement!;
  for (let parent: HTMLElement | null = element; parent && parent !== history; parent = parent.parentElement) {
    if (parent.matches(".turn-work")) (parent as HTMLDetailsElement).open = true;
    else if (parent.matches("details:not([open])")) parent.querySelector<HTMLElement>(":scope > summary")?.click();
    if (parent.matches(".turn-steps > [hidden]")) parent.closest(".turn-work")?.querySelector<HTMLElement>(".turn-earlier")?.click();
    if (parent.matches("[data-clamped]")) parent.closest(".turn-ask")?.querySelector<HTMLElement>(".turn-ask-more")?.click();
    if (parent.matches(".card-body[hidden]")) (parent.previousElementSibling as HTMLElement).click();
  }
  // The clicks above show on the next Vue update; measure after it.
  requestAnimationFrame(() => {
    const rect = range.getBoundingClientRect();
    thread.scrollTop += rect.top - thread.getBoundingClientRect().top - (thread.clientHeight - rect.height) / 2;
    const scroller = element.closest("pre, .diff-scroll, .markdown-table");
    if (scroller) {
      const bounds = scroller.getBoundingClientRect();
      if (rect.left < bounds.left || rect.right > bounds.right) scroller.scrollLeft += rect.left - bounds.left;
    }
  });
}
