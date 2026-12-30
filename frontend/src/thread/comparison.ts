import {reactive} from "vue";
import {API_BASE, request} from "../api/http";
import type {SessionMessage} from "../store/types";

/** One side of a comparison: a destination, its stream so far, and how it ended. */
export interface ComparisonArm {
  id: string;
  label: string;
  provider?: string;
  model?: string;
  state: "queued" | "running" | "done" | "stopped" | "error";
  text: string;
  thinking?: string;
  error?: string | null;
  message_id?: string;
  started_at?: number | null;
  finished_at?: number | null;
  duration_s?: number | null;
  input_tokens?: number | null;
  output_tokens?: number | null;
  cost_usd?: number | null;
  cost_known?: boolean;
}

export interface ComparisonView {
  comparison_id?: string;
  prompt: string;
  source_session_id?: string | null;
  created_at?: number;
  arms: ComparisonArm[];
}

export interface Destination {provider: string; model: string; label?: string}
export interface DestinationPreview extends Destination {isolated: boolean; context: string; charge: string}

const fake = (): boolean => new URLSearchParams(location.search).get("fake") === "1";

/** Two answers the chat already holds, from their message rows. No provider call is made for these. */
export function answersToCompare(messages: readonly SessionMessage[], ids: readonly string[]): SessionMessage[] {
  return ids.map((id) => messages.find((message) => message.message_id === id)).filter(Boolean) as SessionMessage[];
}

export function textOf(message: SessionMessage | undefined): string {
  return (message?.blocks ?? []).filter((block) => block.type === "text").map((block) => block.text ?? "").join("\n").trim();
}

/** Every assistant answer in the chat that has visible text, newest first: what the user may pick to compare. */
export function comparableAnswers(messages: readonly SessionMessage[]): {id: string; text: string; model: string; at: number}[] {
  const rows: {id: string; text: string; model: string; at: number}[] = [];
  for (const message of messages) {
    if (message.role !== "assistant" || !message.message_id) continue;
    const text = textOf(message);
    if (!text) continue;
    const done = (message.done ?? {}) as {provider?: string; model?: string};
    rows.push({id: message.message_id, text, model: [done.provider, done.model].filter(Boolean).join(" · "), at: Number(message.sent_at ?? 0)});
  }
  return rows.reverse();
}

/** A comparison of a frozen prompt: two isolated arms, streamed by attempt, each stopped and retried on its own. */
export function useComparison() {
  const state = reactive<{view: ComparisonView | null; busy: boolean; problem: string | null}>({
    view: null, busy: false, problem: null,
  });
  let stop: (() => void) | undefined;

  function close() {
    stop?.();
    stop = undefined;
  }

  function fail(error: unknown) {
    state.problem = error instanceof Error ? error.message : String(error);
  }

  async function preview(prompt: string, destinations: Destination[]): Promise<DestinationPreview[] | null> {
    if (fake()) return destinations.map((arm) => ({...arm, isolated: true, context: "Read-only, tool-free, from a fixed prompt.", charge: "unknown"}));
    try {
      const view = await request<{arms: DestinationPreview[]}>("comparisons/preview", "POST", {prompt, destinations});
      return view.arms;
    } catch (error) {
      fail(error);
      return null;
    }
  }

  async function existing(sessionId: string, leftId: string, rightId: string): Promise<boolean> {
    close();
    state.busy = true;
    state.problem = null;
    try {
      state.view = fake()
        ? {prompt: "Compare these two answers", arms: [
            {id: "arm-1", label: "Answer A", state: "done", text: "", message_id: leftId},
            {id: "arm-2", label: "Answer B", state: "done", text: "", message_id: rightId}]}
        : await request<ComparisonView>("comparisons/existing", "POST", {session_id: sessionId, left_message_id: leftId, right_message_id: rightId});
      return true;
    } catch (error) {
      fail(error);
      return false;
    } finally {
      state.busy = false;
    }
  }

  async function start(sessionId: string | null, prompt: string, destinations: Destination[]): Promise<boolean> {
    close();
    state.busy = true;
    state.problem = null;
    try {
      const created = fake()
        ? fakeStart(prompt.slice(0, 400), destinations)
        : await request<ComparisonView>("comparisons", "POST", {prompt, destinations, session_id: sessionId ?? undefined});
      state.view = created;
      state.busy = false;
      listen(created);
      return true;
    } catch (error) {
      fail(error);
      state.busy = false;
      return false;
    }
  }

  function listen(view: ComparisonView) {
    const id = view.comparison_id;
    if (!id || fake()) return;
    const source = new EventSource(API_BASE + "comparisons/" + encodeURIComponent(id) + "/events");
    stop = () => source.close();
    source.onmessage = ({data}) => {
      let event: Record<string, unknown>;
      try { event = JSON.parse(data); } catch { return; }
      apply(event);
    };
    source.onerror = () => { if (source.readyState === EventSource.CLOSED) { stop = undefined; } };
  }

  function apply(event: Record<string, unknown>) {
    const arm = state.view?.arms.find((item) => item.id === event.arm_id);
    if (!arm) return;
    switch (event.type) {
      case "arm":
        arm.state = (event.state as ComparisonArm["state"]) ?? arm.state;
        if (event.error) arm.error = String(event.error);
        if (typeof event.duration_s === "number") arm.duration_s = event.duration_s;
        if (typeof event.output_tokens === "number") arm.output_tokens = event.output_tokens;
        if (typeof event.input_tokens === "number") arm.input_tokens = event.input_tokens;
        if (event.cost_known === true || typeof event.cost_usd === "number") arm.cost_known = true;
        if (typeof event.cost_usd === "number") arm.cost_usd = event.cost_usd;
        break;
      case "text_delta":
        arm.text += String(event.text ?? "");
        break;
      case "thinking_delta":
        arm.thinking = (arm.thinking ?? "") + String(event.text ?? "");
        break;
      case "message":
        arm.text = String(event.text ?? arm.text);
        break;
    }
  }

  async function arm(armId: string, action: "stop" | "retry"): Promise<void> {
    const id = state.view?.comparison_id;
    if (!id) return;
    if (fake()) { fakeArm(state.view!, armId, action); return; }
    try {
      state.view = await request<ComparisonView>(`comparisons/${encodeURIComponent(id)}/${action}`, "POST", {arm_id: armId});
      listen(state.view);
    } catch (error) {
      fail(error);
    }
  }

  async function discard(): Promise<void> {
    const id = state.view?.comparison_id;
    close();
    state.view = null;
    state.problem = null;
    if (!id || fake()) return;
    await request<void>(`comparisons/${encodeURIComponent(id)}`, "DELETE").catch(() => {});
  }

  return {state, preview, existing, start, stop: (armId: string) => arm(armId, "stop"), retry: (armId: string) => arm(armId, "retry"), discard};
}

// -- fake mode: plays demo arms locally, with no server calls ------------------------------------------

function fakeStart(prompt: string, destinations: Destination[]): ComparisonView {
  const arms = reactive(destinations.slice(0, 2).map((destination, index) => ({
    id: `arm-${index + 1}`, label: destination.label || destination.model, provider: destination.provider,
    model: destination.model, state: "running" as ComparisonArm["state"], text: "", started_at: Date.now() / 1000,
  })));
  const view = reactive<ComparisonView>({comparison_id: "demo-" + Date.now(), prompt, arms, created_at: Date.now() / 1000});
  arms.forEach((arm, index) => step(arm, index));
  return view;
}

function step(arm: ComparisonArm, index: number) {
  const words = ["Here", "is", "a", "sample", "answer", "from", "this", "model", "."];
  let at = 0;
  const timer = setInterval(() => {
    if (arm.state !== "running") return clearInterval(timer);
    arm.text += (at ? " " : "") + words[at++];
    if (at >= words.length) {
      clearInterval(timer);
      arm.state = "done";
      arm.duration_s = 1.4 + index * 0.6;
      arm.output_tokens = 24 + index * 11;
      arm.cost_known = index === 1;
      arm.cost_usd = index === 1 ? 0.0021 : null;
    }
  }, 120 + index * 40);
}

function fakeArm(view: ComparisonView, armId: string, action: "stop" | "retry") {
  const arm = view.arms.find((item) => item.id === armId);
  if (!arm) return;
  if (action === "stop") { arm.state = "stopped"; arm.duration_s = 0.8; return; }
  arm.state = "running";
  arm.text = "";
  arm.error = null;
  step(arm, view.arms.indexOf(arm));
}
