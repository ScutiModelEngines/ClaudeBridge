import type { MessageBlock } from "../api/types";
import type { SessionMessage, SessionState, ToolRecord } from "../store/types";
import { textOf, withoutAttachmentNote } from "./message-text";
import { wrapProcess } from "./process";
import { cardsFor, runSummary, type Call } from "./tool-calls";
import type { FoldNode, HistoryItem, MessageNode, PartNode, ThinkingNode } from "./types";

export interface HistoryModel { items: HistoryItem[]; empty: boolean }
export interface HistoryFlags { busy: boolean; done: boolean; editingId: string | undefined }

interface Run { key: string; calls: Call[]; parts: {thinking: ThinkingNode[]; calls: Call[]}[] }

const toolOnly = (message?: SessionMessage): boolean => message?.role === "assistant"
  && !!message.blocks?.some((block) => block?.type === "tool_use")
  && message.blocks.every((block) => !block || block.type === "tool_use" || block.type === "thinking"
    || (block.type === "text" && !(block.text ?? "").trim()));

// The same block for the same record, so an unchanged card is not drawn again.
const looseBlocks = new WeakMap<ToolRecord, MessageBlock>();
function looseBlock(id: string, info: ToolRecord): MessageBlock {
  let block = looseBlocks.get(info);
  if (!block) looseBlocks.set(info, block = {type: "tool_use", id});
  return block;
}

function previewsFor(calls: Call[]): HistoryItem[] {
  return calls.flatMap(({toolId, info}) =>
    info?.media?.file ? [{kind: "media" as const, key: toolId, file: info.media.file}] : []);
}

// The fold of a run of tool-only messages, then its generated files, then the newest thinking.
function paint(run: Run, busy: boolean): HistoryItem[] {
  // The newest thinking (live or last) stays below the fold, so the latest thing is always at the bottom.
  const latest = run.parts[run.parts.length - 1]?.thinking ?? [];
  const children = run.parts.flatMap(({thinking, calls}, index): HistoryItem[] =>
    [...(index === run.parts.length - 1 ? [] : thinking), ...cardsFor(calls)]);
  const fold: FoldNode = {kind: "fold", key: run.key, process: false, children,
    label: runSummary(run.calls.map(({info, block}) => String(info?.name ?? block.name))),
    running: busy && run.calls.some(({info}) => info && !info.complete)};
  return [fold, ...previewsFor(run.calls), ...latest];
}

// One set of buttons per turn: under a request, and under the last reply before the next request.
function finalReplies(entries: SessionMessage[], tools: boolean[]): boolean[] {
  const final = new Array<boolean>(entries.length);
  let laterReply = false;
  for (let index = entries.length - 1; index >= 0; index--) {
    const reply = entries[index].role === "assistant";
    if (!reply) laterReply = false;
    final[index] = !laterReply;
    laterReply = reply && (laterReply || !tools[index]);
  }
  return final;
}

export function buildHistory(session: SessionState | undefined, flags: HistoryFlags): HistoryModel {
  const entries = session?.messages ?? [];
  const nodes: HistoryItem[] = [];
  if (session?.displayDate) nodes.push({kind: "date", key: "date", text: session.displayDate});
  const used = new Set<string>();
  const toolFlags = entries.map(toolOnly);
  const final = finalReplies(entries, toolFlags);
  const tail = [...entries].reverse().find((message) => message.role === "assistant");
  let lastUser = -1;
  entries.forEach((entry, index) => { if (entry.role === "user") lastUser = index; });
  let shownName = false;
  let run: Run | undefined;
  let lastFlush: {run: Run; at: number; count: number} | undefined;
  let lastReply: MessageNode | undefined;
  const flushRun = () => {
    if (!run) return;
    const group = paint(run, flags.busy);
    lastFlush = {run, at: nodes.length, count: group.length};
    nodes.push(...group);
    run = undefined;
  };

  for (const [index, message] of entries.entries()) {
    const key = message.message_id ?? "message-" + index;
    const user = message.role === "user";
    const tools = toolFlags[index];
    // The name shows once per run of replies (tool-only messages show none): again only after the user spoke.
    if (entries[index - 1]?.role !== message.role) shownName = false;
    let named = !tools && !shownName;
    if (!tools) shownName = true;
    const caret = flags.busy && message === tail && !!message.partial;
    const editing = flags.editingId !== undefined && flags.editingId === message.message_id;
    // The closing reply stays visible when run details collapse.
    const closing = message.role === "assistant" && final[index] && !tools && (index < lastUser || flags.done)
      && textOf(message).trim() !== "";
    if (closing) named = true;

    const parts: PartNode[] = [];
    const calls: Call[] = [];
    let group: Call[] | undefined;
    const groups: {part: number; calls: Call[]}[] = [];
    let thoughts = 0;
    const attached = !!message.blocks?.some((block) => block?.type === "attachment");
    for (const [at, block] of (message.blocks ?? []).entries()) {
      if (!block) continue;
      if (block.type !== "tool_use") group = undefined;
      if (block.type === "thinking") {
        parts.push({kind: "thinking", key: `${key}:t${thoughts++}`, text: String(block.thinking ?? block.text ?? "")});
      } else if (block.type === "tool_use") {
        if (!group) {
          group = [];
          groups.push({part: parts.length, calls: group});
          parts.push({kind: "activity", key: `${key}:a${groups.length}`, cards: []});
        }
        const toolId = block.id ?? block.tool_use_id;
        if (toolId == null || used.has(toolId)) continue;
        used.add(toolId);
        const call = {toolId, info: session?.tools?.get(toolId), block};
        group.push(call);
        calls.push(call);
      } else if (block.type === "text" && !editing) {
        const raw = block.text ?? "";
        const text = attached ? withoutAttachmentNote(raw) : raw;
        if (text.trim()) parts.push({kind: "text", key: `${key}:x${at}`, text});
      }
    }
    for (const each of groups) parts[each.part] = {kind: "activity", key: parts[each.part].key, cards: cardsFor(each.calls)};

    let turn: SessionMessage[] | undefined;
    if (!editing && final[index] && !caret && !message.partial && !(!user && flags.busy && message === tail)) {
      let from = index;
      if (!user) while (from > 0 && entries[from - 1].role === "assistant") from--;
      turn = entries.slice(from, index + 1);
    }
    const node: MessageNode = {kind: "message", key, message, user, tools, named, caret, editing, closing, parts, turn};
    if (index === entries.length - 1 && !user && !tools) lastReply = node;

    if (tools) {
      run ??= {key, calls: [], parts: []};
      run.calls.push(...calls);
      run.parts.push({thinking: parts.filter((part) => part.kind === "thinking"), calls});
    } else {
      flushRun();
      nodes.push(node, ...previewsFor(calls));
    }
  }

  // Calls no message holds yet (running now, or whose message was replaced) join the fold of the last tool run, or
  // sit above the last reply, so a reply is never followed by tool calls.
  const loose: Call[] = [];
  for (const [id, info] of session?.tools ?? []) {
    if (!used.has(id) && info.name) loose.push({toolId: id, info, block: looseBlock(id, info)});
  }
  const empty = !entries.length && !loose.length;
  // Right under a fold of the same turn, they join that fold: one block, not two.
  if (!run && loose.length && lastFlush && lastReply && nodes[lastFlush.at + lastFlush.count] === lastReply) {
    lastFlush.run.calls.push(...loose);
    lastFlush.run.parts.push({thinking: [], calls: loose.splice(0)});
    nodes.splice(lastFlush.at, lastFlush.count, ...paint(lastFlush.run, flags.busy));
  }
  const streamingAt = !run && loose.length && lastReply ? nodes.indexOf(lastReply) : -1;
  if (loose.length) {
    run ??= {key: "working", calls: [], parts: []};
    run.calls.push(...loose);
    run.parts.push({thinking: [], calls: loose});
  }
  const before = nodes.length;
  flushRun();
  if (streamingAt >= 0) nodes.splice(streamingAt, 0, ...nodes.splice(before));
  return {items: wrapProcess(nodes, flags.done), empty};
}

