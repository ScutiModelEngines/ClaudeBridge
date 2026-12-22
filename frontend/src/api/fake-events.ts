import type { Event } from "./types";
import { rows, usage } from "./fake-data";

export const now = () => Date.now() / 1000;
export const journals: Record<string, (Event & {seq: number})[]> = {};
const listeners: Record<string, Set<(event: Event) => void>> = {};
const timers: Record<string, Set<ReturnType<typeof setTimeout>>> = {};
let nextId = 0;
export const nextDemoId = () => ++nextId;

export const turn = (message_id: string, role: string, text: string, display_time = "") =>
  ({ type: "message", message_id, role, blocks: [{ type: "text", text }], display_time });
export const tool = (id: string, name: string, input: unknown) => ({ type: "tool_use", tool_use_id: id, name, input });
export const result = (id: string, content: unknown, is_error = false) => ({ type: "tool_result", tool_use_id: id, content, is_error });
export const status = (state: string) => ({ type: "status", state });

export function emit(id: string, event: Event) {
  const row = rows[id];
  if (!row) return;
  const journal = journals[id] ?? [];
  const last = journal[journal.length - 1];
  const entry = { ...event, session_id: id, seq: (last?.seq ?? 0) + 1 };
  journal.push(entry);
  journals[id] = journal;
  if (event.type === "status" && typeof event.state === "string") row.state = event.state;
  if (event.type === "usage" && typeof event.cost_usd === "number") row.cost_usd = event.cost_usd;
  for (const listener of listeners[id] ?? []) listener(entry);
}

export function cancelTurn(id: string) {
  for (const timer of timers[id] ?? []) clearTimeout(timer);
  delete timers[id];
}

export function streamTurn(id: string, opening: string, completion: string, hold = 2400) {
  cancelTurn(id);
  const key = "reply-" + nextDemoId();
  emit(id, status("requesting"));
  const advance = [
    setTimeout(() => {
      emit(id, status("streaming"));
      emit(id, { type: "thinking_delta", message_id: key, block: 0, text: "Checking session state." });
      emit(id, { type: "text_delta", message_id: key, block: 1, text: opening });
    }, 220),
    setTimeout(() => emit(id, { type: "text_delta", message_id: key, block: 1, text: "…" }), 900),
    setTimeout(() => {
      emit(id, {
        type: "message",
        message_id: key,
        role: "assistant",
        blocks: [
          { type: "thinking", thinking: "Checking session state." },
          { type: "text", text: opening + ". " + completion },
        ],
      });
      emit(id, { type: "usage", ...usage });
      emit(id, status("idle"));
      delete timers[id];
    }, hold),
  ];
  timers[id] = new Set(advance);
}

export const events = {
  openEvents(id: string, lastSeq: number | null | undefined, onEvent: (event: Event) => void, onState?: (state: string) => void) {
    let closed = false;
    const group = listeners[id] ?? new Set<(event: Event) => void>();
    listeners[id] = group;
    queueMicrotask(() => {
      if (closed) return;
      onState?.("open");
      for (const event of journals[id] ?? []) {
        if (event.seq > (lastSeq ?? 0)) onEvent(event);
      }
      if (!closed) group.add(onEvent);
    });
    return () => {
      closed = true;
      group.delete(onEvent);
      if (!group.size && listeners[id] === group) delete listeners[id];
    };
  },
};
