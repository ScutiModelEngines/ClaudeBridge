import { textOf } from "./message-text";
import { callStatus, resolvedTool } from "./tool-calls";
import type { HistoryItem, CardNode } from "./types";
import type { TurnNode } from "./turns";

export type ToolStatus = "Complete" | "Failed" | "Running" | "Unknown";

/** What a tool card shows and what the search may compare: never its arguments or output. */
export interface ToolMeta {
  name: string;
  label: string;
  status: ToolStatus;
  path?: string;
  recorded: boolean;
}

export interface ToolEntry extends ToolMeta {
  id: string;
  turnKey: string;
  turnIndex: number;
  cardKey: string;
  repeat: number;
}

export interface ToolTurn {
  turnKey: string;
  turnIndex: number;
  title: string;
  entries: ToolEntry[];
}

export interface ToolIndex {
  turns: ToolTurn[];
  /** Tool calls in the chat, counting each call of a coalesced card. */
  total: number;
  /** Some tool calls have no saved record, so their status and path are unknown. */
  partial: boolean;
  missing: number;
}

export interface ToolSearch {
  query: string;
  groups: ToolTurn[];
  total: number;
  partial: boolean;
  missing: number;
}

export function toolMeta(card: Pick<CardNode, "block" | "info">): ToolMeta {
  const data = resolvedTool(card.block, card.info);
  const name = String(data.name ?? "Tool");
  const input = data.input as { file_path?: unknown } | null | undefined;
  const recorded = !!card.info;
  const status = callStatus(card.info);
  const path = typeof input?.file_path === "string" ? input.file_path : undefined;
  return { name, label: name.split("__").pop() || name, status, path, recorded };
}

function collectCards(items: readonly HistoryItem[], out: CardNode[], seen: Set<string>): void {
  for (const item of items) {
    if (item.kind === "card") {
      if (!seen.has(item.key)) {
        seen.add(item.key);
        out.push(item);
      }
    } else if (item.kind === "activity") collectCards(item.cards, out, seen);
    else if (item.kind === "fold") collectCards(item.children, out, seen);
    else if (item.kind === "message") collectCards(item.parts.flatMap((part) => part.kind === "activity" ? part.cards : []), out, seen);
  }
}

function turnTitle(turn: TurnNode, index: number): string {
  const asked = turn.ask ? textOf(turn.ask.message).replace(/\s+/g, " ").trim() : "";
  if (!asked) return `Turn ${index + 1}`;
  return asked.length > 72 ? asked.slice(0, 71).trimEnd() + "…" : asked;
}

export function toolIndex(turns: readonly TurnNode[]): ToolIndex {
  const groups: ToolTurn[] = [];
  let total = 0;
  let missing = 0;
  turns.forEach((turn, turnIndex) => {
    const cards: CardNode[] = [];
    collectCards([...turn.answer, ...turn.work], cards, new Set());
    if (!cards.length) return;
    const entries = cards.flatMap((card): ToolEntry[] => {
      const meta = toolMeta(card);
      const calls = card.calls ?? [{id: card.key, status: meta.status}];
      return calls.map(({id, status}) => {
        const recorded = status !== "Unknown";
        if (!recorded) missing++;
        return {...meta, id: turn.key + ":" + id, status, recorded, turnKey: turn.key, turnIndex, cardKey: card.key, repeat: 1};
      });
    });
    total += entries.reduce((sum, entry) => sum + entry.repeat, 0);
    groups.push({ turnKey: turn.key, turnIndex, title: turnTitle(turn, turnIndex), entries });
  });
  return { turns: groups, total, partial: missing > 0, missing };
}

function matches(entry: ToolEntry, terms: string[]): boolean {
  const haystack = [entry.label, entry.name, entry.status, entry.path ?? ""].join(" ").toLowerCase();
  return terms.every((term) => haystack.includes(term));
}

export function searchToolIndex(index: ToolIndex, query: string): ToolSearch {
  const terms = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const groups: ToolTurn[] = [];
  let total = 0;
  for (const turn of index.turns) {
    const entries = terms.length ? turn.entries.filter((entry) => matches(entry, terms)) : turn.entries;
    if (!entries.length) continue;
    total += entries.reduce((sum, entry) => sum + entry.repeat, 0);
    groups.push({ ...turn, entries });
  }
  return { query, groups, total, partial: index.partial, missing: index.missing };
}

export function searchTools(turns: readonly TurnNode[], query: string): ToolSearch {
  return searchToolIndex(toolIndex(turns), query);
}
