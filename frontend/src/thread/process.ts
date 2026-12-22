import { runSummary } from "./tool-calls";
import type { HistoryItem, MessageNode } from "./types";

function toolNames(items: HistoryItem[]): string[] {
  return items.flatMap((item): string[] => {
    if (item.kind === "card") return Array<string>(item.repeat).fill(String(item.info?.name ?? item.block.name ?? "Tool"));
    if (item.kind === "activity") return toolNames(item.cards);
    if (item.kind === "fold") return toolNames(item.children);
    return [];
  });
}

const isCloser = (item: HistoryItem): item is MessageNode => item.kind === "message" && item.closing;

// Of a finished turn, everything but your request and the closing reply (thinking, short notes, tool calls and the
// closing reply's own thinking and calls) goes into one fold named after its tool calls, closed by default. A turn
// that still runs shows everything as it happens.
export function wrapProcess(nodes: HistoryItem[], done: boolean): HistoryItem[] {
  const out: HistoryItem[] = [];
  let segment: HistoryItem[] = [];
  const flush = (last: boolean) => {
    let at = segment.length - 1;
    while (at >= 0 && !isCloser(segment[at])) at--;
    if (at < 0 || (last && !done)) {
      out.push(...segment);
      segment = [];
      return;
    }
    const closer = segment[at] as MessageNode;
    const own: HistoryItem[] = [];
    for (const part of closer.parts) if (part.kind === "thinking") own.push(part);
    for (const part of closer.parts) if (part.kind === "activity") own.push(part);
    // Generated files are turn outputs, not process details. Keep the same players outside closed folds.
    const previews = segment.filter((node) => node.kind === "media");
    const body = [...segment.filter((node, index) => index !== at && node.kind !== "media"), ...own]
      .filter((node) => node.kind !== "activity" || node.cards.length);
    // A lone tool fold already is one line; wrapping it would show the same summary twice.
    if (body.length === 1 && body[0].kind === "fold") out.push(body[0]);
    else if (body.length) {
      out.push({kind: "fold", key: "process:" + closer.key, process: true, running: false,
        label: runSummary(toolNames(body)), children: body});
    }
    out.push(...previews, {...closer, parts: closer.parts.filter((part) => part.kind === "text")});
    segment = [];
  };
  for (const node of nodes) {
    if (node.kind === "message" && node.user) {
      flush(false);
      out.push(node);
    } else segment.push(node);
  }
  flush(true);
  return out;
}
