import type { Event, MessageBlock, SessionRow, Todo, WaitingItem } from "../api/types";
import type { Notice, PermissionRequest, PermissionResult, SessionMessage, SessionState, StoreState, ToolRecord, WorkedEntry } from "./types";

export type {PermissionRequest, SessionMessage, WorkedEntry};

export const canSend = (status: string | null | undefined): boolean => ["idle", "stopped", "error"].includes(status ?? "");

export function eventStart(seconds: number | null | undefined): number | undefined {
  return typeof seconds === "number" && Number.isFinite(seconds) ? seconds * 1000 : undefined;
}

// Adds the blocks of one line to the blocks a message already has. Positions stay as they are (streamed text sits at
// its block index, the tool blocks it lacks are holes): a block equal to one already there replaces it, a tool call
// with the same id replaces its call, any other fills the first hole or goes at the end.
export function mergeBlocks(have: MessageBlock[] = [], incoming: MessageBlock[] = []): MessageBlock[] {
  const blocks = have.slice();
  const content = (block: MessageBlock | undefined) => block?.text ?? block?.thinking;
  for (const block of incoming) {
    if (!block || (block.type !== "tool_use" && !content(block))) continue;
    let at = blocks.findIndex((known) => known && known.type === block.type
      && (block.type === "tool_use" ? known.id === block.id : content(known) === content(block)));
    if (at < 0 && block.type !== "tool_use") {
      // Streamed text that is still shorter than the finished block (or the reverse) is the same block.
      at = blocks.findIndex((known) => known && known.type === block.type
        && ((content(block) ?? "").startsWith(content(known) ?? "\u0000")
          || (content(known) ?? "").startsWith(content(block) ?? "\u0000")));
    }
    if (at < 0) {
      at = Array.from(blocks, (known) => known).findIndex((known) => !known);
      if (at < 0) at = blocks.length;
    }
    blocks[at] = block;
  }
  return blocks;
}

// One entry per source and model; its rate is the average of the answers that had one.
export function addAnswer(
  worked: WorkedEntry[],
  route: {source: string; model: string},
  rate: number | null | undefined,
): WorkedEntry[] {
  const at = worked.findIndex((each) => each.source === route.source && each.model === route.model);
  const old = at >= 0 ? worked[at] : {...route, tokens_per_s: null, samples: 0};
  const entry = typeof rate === "number" && Number.isFinite(rate) && rate > 0
    ? {...old, samples: old.samples + 1, tokens_per_s: Math.round(10 * ((old.tokens_per_s ?? 0) * old.samples + rate) / (old.samples + 1)) / 10}
    : old;
  return at >= 0 ? worked.map((each, index) => index === at ? entry : each) : [...worked, entry];
}

export interface StoreCtx {
  state: StoreState;
  session: (id: string) => SessionState;
  syncMeta: (target: SessionState, data: Partial<SessionRow>) => void;
  syncStatus: (target: SessionState, status: string, startedAt?: number | null) => void;
  syncRow: (data: Partial<SessionRow> & {id: string}) => void;
  snapshot: (data: SessionRow) => void;
  select: (id: string | null) => void;
  syncPermissions: (target: SessionState, id: string) => void;
  endLoading: (target: SessionState) => void;
  cursors: Map<string, number>;
  permissions: Map<string, Map<string, PermissionRequest>>;
  notify: () => void;
}

const historyEvents = new Set(["rewind", "text_delta", "thinking_delta", "message", "tool_use", "tool_result", "media", "usage"]);

function findLastIndex<T>(list: T[], pred: (item: T, index: number) => boolean): number {
  for (let i = list.length - 1; i >= 0; i--) if (pred(list[i], i)) return i;
  return -1;
}

export function dispatchEvent(event: Event, ctx: StoreCtx): void {
  const {session_id: id, seq, type, ...data} = event;
  const {state, session, syncMeta, syncStatus, syncRow, snapshot, select, syncPermissions, cursors, permissions, notify, endLoading} = ctx;

  if (type === "ui:sessions") {
    for (const item of [...(data.sessions as SessionRow[])].reverse()) snapshot(item);
    notify();
    return;
  }
  if (type === "ui:session") {
    snapshot(data.session as SessionRow);
    notify();
    return;
  }
  if (type === "ui:remove") {
    state.sessions = state.sessions.filter((row) => row.id !== id);
    if (id != null) {
      if (state.activeId === id) select(null);
      delete state.byId[id];
      cursors.delete(id);
      permissions.delete(id);
    }
    notify();
    return;
  }
  if (id == null) return;
  const target = session(id);
  if (type === "ui:dismiss") {
    target.notice = null;
    notify();
    return;
  }
  if (!Number.isInteger(seq) || (seq as number) <= (cursors.get(id) ?? -1)) return;
  cursors.set(id, seq as number);
  if (target.loading === true) { // settings come first, the messages right behind them
    target.loading = "arriving";
    setTimeout(() => endLoading(target), 300);
  }
  if (historyEvents.has(type) || (type === "session" && data.display_date !== undefined)) target.historyRevision++;
  const messages = target.messages;
  switch (type) {
    case "session":
      syncMeta(target, data);
      syncRow({id, ...target.meta});
      break;
    case "status":
      if (canSend(target.status) && !canSend(data.state as string | null | undefined)) {
        target.route = null; // a new turn starts its own list
        target.worked = [];
        target.speed = null;
      }
      syncStatus(target, data.state as string, data.started_at);
      if (!["requesting", "streaming", "waiting_permission"].includes(data.state as string)) {
        permissions.delete(id);
        syncPermissions(target, id);
      }
      syncRow({id, state: data.state});
      break;
    case "text_delta":
    case "thinking_delta": {
      const index = findLastIndex(messages, (message) => message.message_id === data.message_id);
      const message = messages[index] ?? {message_id: data.message_id, role: "assistant", blocks: []};
      const blocks = (message.blocks ?? []).slice();
      const key = type === "text_delta" ? "text" : "thinking";
      const at = data.block as number;
      blocks[at] = {type: key, [key]: (blocks[at]?.[key] ?? "") + data.text};
      target.messages[index < 0 ? target.messages.length : index] = {...message, blocks, partial: true};
      break;
    }
    case "message": {
      const index = findLastIndex(messages, (message) => message.message_id === data.message_id);
      const lastUser = findLastIndex(messages, (message) => message.role === "user");
      const local = messages[lastUser];
      const localBlocks = local?.blocks ?? [];
      const echoesLocal = local?.local && data.role === "user" && data.blocks?.length === localBlocks.length
        && data.blocks?.[0]?.text === localBlocks[0]?.text;
      // Claude Code sends one line per content block of an assistant message, all with the same id. They add up,
      // as they do when a saved conversation is read back; a later line must not wipe the blocks before it.
      const merged = index >= 0 && data.role === "assistant" ? {...data, blocks: mergeBlocks(messages[index].blocks, data.blocks)} : data;
      target.messages[index >= 0 ? index : echoesLocal ? lastUser : target.messages.length] = merged;
      break;
    }
    case "waiting":
      target.waiting = data.items as WaitingItem[];
      break;
    case "rewind": {
      const index = messages.findIndex((message) => message.message_id === data.message_id);
      if (index >= 0) target.messages.length = index;
      // Tool calls of the dropped turn belong to no message now: forget them, or they show as a loose fold.
      if (target.tools) {
        const kept = new Set(target.messages.flatMap((message) => (message.blocks ?? [])
          .map((block) => block?.id ?? block?.tool_use_id)));
        for (const key of [...target.tools.keys()]) if (!kept.has(key)) target.tools.delete(key);
      }
      break;
    }
    case "tool_use":
    case "tool_result": {
      const tools = target.tools ??= new Map<string, ToolRecord>();
      const key = data.tool_use_id as string;
      const previous = tools.get(key);
      const started = eventStart(data.started_at) ?? previous?.started ?? Date.now();
      tools.set(key, {...previous, ...data, started, ...(type === "tool_result" ? {complete: true} : {})});
      break;
    }
    case "media": {
      const {tool_use_id: key, file, name} = data;
      if (typeof key !== "string" || typeof file !== "string" || !file || /[/\\]/.test(file)) break;
      const tools = target.tools ??= new Map<string, ToolRecord>();
      const previous = tools.get(key);
      // Replace the record so the tool-card cache sees the media event as an update.
      if (previous?.media?.file !== file) {
        tools.set(key, {...previous, name: previous?.name ?? name, complete: true, media: {file}});
      }
      break;
    }
    case "permission_request": {
      if (!permissions.has(id)) permissions.set(id, new Map());
      const pending = permissions.get(id)!;
      pending.set(data.request_id as string, data as PermissionRequest);
      syncPermissions(target, id);
      target.permissionResult = null;
      break;
    }
    case "permission_resolved": {
      const pending = permissions.get(id);
      const resolved = pending?.get(data.request_id as string);
      pending?.delete(data.request_id as string);
      syncPermissions(target, id);
      if (resolved) target.permissionResult = {...data, name: resolved.name} as PermissionResult;
      break;
    }
    case "todos":
      target.todos = data.items as Todo[];
      break;
    case "route": {
      const route = data.source && data.model ? {source: data.source, model: data.model} : null;
      if (!data.answered) target.route = route;
      else if (route) target.worked = addAnswer(target.worked, route, data.tokens_per_s);
      break;
    }
    case "speed":
      target.speed = {model: data.model as string, tokens_per_s: data.tokens_per_s as number | null};
      break;
    case "background":
      target.backgroundTasks = data.count as number;
      syncRow({id, background_tasks: data.count as number});
      break;
    case "usage":
      Object.assign(target.usage, data);
      syncRow({id, cost_usd: data.cost_usd});
      if (data.finished_at != null) {
        // The turn's closing line goes under its last answer: the last message that is not only tool calls.
        const lastUser = findLastIndex(messages, (message) => message.role === "user");
        const answered = findLastIndex(messages, (message, at) => at > lastUser && message.role === "assistant"
          && !!message.blocks?.some((block) => block?.type === "text"));
        if (answered >= 0) target.messages[answered] = {...messages[answered], done: {
          duration_s: data.duration_s, finished_at: data.finished_at, provider: data.provider, model: data.model,
          worked: target.worked, speeds: data.speeds || []}};
        target.route = null; // the next turn shows its own routes
        target.worked = [];
        target.speed = null;
      }
      break;
    case "context":
      Object.assign(target.context, {instructions: undefined, memory_files: undefined}, data);
      break;
    case "notice":
    case "error":
      target.notice = {...data, type} as Notice;
      break;
  }
  notify();
}
