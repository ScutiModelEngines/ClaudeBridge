import type { SessionMessage } from "../store/types";
import type { CardNode, HistoryItem, MessageNode } from "./types";

/** One question with everything that came after it: the answer, and the steps that led to it. */
export interface TurnNode {
  kind: "turn";
  key: string;
  ask?: MessageNode;
  answer: HistoryItem[];
  work: HistoryItem[];
  steps: number;
  done: NonNullable<SessionMessage["done"]>[];
}

const isStep = (item: HistoryItem): item is CardNode => item.kind === "card";

function splitMessage(node: MessageNode): {shown: MessageNode; work: HistoryItem[]} {
  const work = node.parts.flatMap((part): HistoryItem[] =>
    part.kind === "activity" ? part.cards : part.kind === "thinking" ? [part] : []);
  return {shown: work.length ? {...node, parts: node.parts.filter((part) => part.kind === "text")} : node, work};
}

// A fold becomes its steps, thinking and notes, in the order they happened.
function flatten(item: HistoryItem): HistoryItem[] {
  if (item.kind === "fold") return item.children.flatMap(flatten);
  if (item.kind === "activity") return item.cards;
  if (item.kind !== "message") return [item];
  const {shown, work} = splitMessage(item);
  return shown.parts.length || !work.length ? [shown, ...work] : work;
}

function finish(key: string, ask: MessageNode | undefined, items: HistoryItem[]): TurnNode {
  const done = items.flatMap((item) => item.kind === "fold" ? item.children : [item])
    .flatMap((item) => item.kind === "message" && !item.caret && item.message.done ? [item.message.done] : []);
  const answer: HistoryItem[] = [];
  const work: HistoryItem[] = [];
  for (const item of items) {
    if (item.kind === "message") {
      const split = splitMessage(item);
      answer.push(split.shown);
      work.push(...split.work);
    } else if (item.kind === "media") answer.push(item);
    else work.push(...flatten(item));
  }
  const steps = work.filter(isStep).reduce((sum, card) => sum + card.repeat, 0);
  // Thinking alone is no reason for a column.
  return steps ? {kind: "turn", key, ask, answer, work, steps, done}
    : {kind: "turn", key, ask, answer: items, work: [], steps, done};
}

export function groupTurns(items: HistoryItem[]): TurnNode[] {
  const turns: TurnNode[] = [];
  let ask: MessageNode | undefined;
  let rest: HistoryItem[] = [];
  const flush = () => {
    if (ask || rest.length) turns.push(finish(ask?.key ?? "start", ask, rest));
    rest = [];
  };
  for (const item of items) {
    if (item.kind === "date") continue;
    if (item.kind === "message" && item.user) {
      flush();
      ask = item;
    } else rest.push(item);
  }
  flush();
  return turns;
}
