import type { Transport, DemoChat, Attachment, SessionFields, SessionPatch, HandoffDraft, HandoffRequest, HandoffResult, RecoveryState, RecoveryRequest } from "./types";
import type { Store } from "../store/types";
import { demoId, rows, context, permissionInput } from "./fake-data";
import { now, nextDemoId, journals, emit, cancelTurn, streamTurn, turn, tool, result, status, events } from "./fake-events";
import { scriptedHistory } from "./fake-history";
import { freeModels } from "./fake-free-models";
import { demoSettings, currentSettings } from "./fake-settings";
import { failover } from "./fake-failover";
import { fakeProfile } from "./fake-profile";
import { demoChanges } from "./fake-changes";
import { demoWorkflow } from "./fake-workflow";

export { demoMediaUrl } from "./fake-data";

export const fake: Transport & { initDemo(store: Store, chat: DemoChat): Promise<void> } = {
  ...freeModels,
  ...demoSettings,
  ...events,
  ...fakeProfile,
  ...demoWorkflow({
    createSession: fields => fake.createSession(fields),
    patchSession: (id, fields) => fake.patchSession(id, fields),
    sendMessage: (id, text) => fake.sendMessage(id, text),
  }),
  async getQuota() {
    return {windows: [
      {used_percent: 3, window_minutes: 300, resets_at: Math.floor(now()) + 2 * 3600 + 14 * 60},
      {used_percent: 92.4, window_minutes: 10080, resets_at: Math.floor(now()) + 5 * 86400 + 3 * 3600}
    ]};
  },
  async getHandoff(id: string) {
    const row = rows[id];
    if (!row) throw new Error("Session not found.");
    return {
      session_id: id, title: row.title, cwd: row.cwd, provider: row.provider, model: row.model,
      effort: row.effort, permission_mode: row.permission_mode, outcome: "interrupted",
      revision: Math.floor(now()) - 300,
      sections: {
        goal: `Continue the work of “${row.title}” in ${row.cwd}.`,
        decisions: "No decision was recorded yet.",
        completed: "- 2 task(s) marked complete\n- 1 file(s) edited",
        changed_paths: "- D:/Work/ClaudeBridge/src/ui/routes/workflow_routes.py",
        failed_checks: "- Last tool error class: edit",
        next_action: "The turn was interrupted: inspect what changed, then continue from the last confirmed step."
      },
      default_sections: ["goal", "completed", "changed_paths", "failed_checks", "next_action"]
    } as HandoffDraft;
  },
  async launchHandoff(id: string, fields: HandoffRequest) {
    await new Promise((resolve) => setTimeout(resolve, 500));
    const created = "session-" + nextDemoId();
    return { session_id: created, duplicate: false, provider: fields.provider, model: fields.model, cwd: fields.cwd,
             title: fields.title ?? "Handoff of " + rows[id]?.title } as HandoffResult;
  },
  async getRecovery(id: string) {
    const row = rows[id];
    if (!row) throw new Error("Session not found.");
    return {
      session_id: id, title: row.title, cwd: row.cwd, state: "stopped", connection: "closed", outcome: "interrupted",
      revision: Math.floor(now()) - 300, interrupted: true, recoverable: true, needs_inspection: true,
      confirmed_edits: ["D:/Work/ClaudeBridge/src/ui/routes/workflow_routes.py"],
      uncertain_tools: [{ name: "Edit", started_at: Math.floor(now()) - 600 }],
      outstanding: { pending: 1 }, last_tool: { name: "Edit", outcome: "error", duration_s: 12 }
    } as RecoveryState;
  },
  async actOnRecovery(id: string, fields: RecoveryRequest) {
    await new Promise((resolve) => setTimeout(resolve, 500));
    if (fields.action === "dismiss") return { action: "dismiss", session_id: id, launched: null };
    if (fields.action === "inspect") return { action: "inspect", session_id: id, launched: null };
    const row = rows[id];
    const created = "session-" + nextDemoId();
    return { action: fields.action, session_id: id,
             launched: { session_id: created, duplicate: false, provider: fields.provider ?? row?.provider ?? "codex",
               model: fields.model ?? row?.model ?? "sonnet", cwd: fields.cwd ?? row?.cwd ?? "",
               title: fields.title } as HandoffResult };
  },
  async getChanges(id: string, turn?: string) {
    return demoChanges(id, turn);
  },
  async getFailover() {
    return { enabled: failover.enabled, destinations: failover.destinations.map((row) => ({ ...row })),
             providers: [{ id: "codex", label: "Codex" }, { id: "claude", label: "Claude" }, { id: "minimax", label: "MiniMax API" }] };
  },
  async saveFailover(fields: {enabled: boolean; destinations: {provider: string; model: string}[]}) {
    failover.enabled = fields.enabled;
    failover.destinations = fields.destinations.map((row) => ({ ...row }));
    return fake.getFailover();
  },
  async classifyFailover(status: number | null, code: string | null) {
    const kind = code === "usage_limit_reached" || code === "insufficient_quota" ? "quota"
      : code === "rate_limit_exceeded" || status === 429 || (status ?? 0) >= 502 ? "transient"
      : status === 401 || status === 403 ? "auth" : status === 400 ? "validation" : "unknown";
    return { class: kind, eligible: kind === "quota" || kind === "transient" };
  },
  async listSessions() {
    return Object.values(rows).map((row) => ({ ...row }));
  },
  async listSkills() {
    return [{ name: "impeccable", description: "Design, polish and audit the interface" }];
  },
  async createSession(fields: SessionFields) {
    if (fields.provider === "minimax") throw new Error("MiniMax API: not set up. Run setup.bat routers.");
    if (fields.resume) await new Promise((resolve) => setTimeout(resolve, 1200));
    const id = "session-" + nextDemoId();
    const defaults = currentSettings;
    const row = { cwd: defaults.default_cwd, provider: defaults.default_provider, model: defaults.default_model,
      effort: defaults.default_effort, permission_mode: defaults.default_permission_mode, ...fields, claude_session_id: fields.resume ?? null, id, title: "New session", state: "idle", last_activity: now() };
    rows[id] = row;
    emit(id, { type: "session", ...row });
    return { ...row };
  },
  async unqueue(id: string) {
    emit(id, { type: "waiting", items: [] });
  },
  async steer(id: string) {
    emit(id, { type: "waiting", items: [] });
  },
  async sendMessage(id: string, text: string, attachments: Attachment[] = [], queue?: boolean) {
    if (queue !== undefined) return emit(id, { type: "waiting", items: [{ id: "w1", text, mode: queue ? "queue" : "steer" }] });
    const row = rows[id];
    if (row.state === "stopped" || row.state === "error") {
      await new Promise((resolve) => setTimeout(resolve, 1400));
      if (rows[id] !== row) throw new Error("Session not found.");
    }
    if (text === "/compact") emit(id, { type: "context", ...context, compacted_at: now() });
    const replies: Record<string, string> = {
      "/help": "Try /context, /compact or /review.",
      "/context": "Context usage is available in the right panel.",
      "/compact": "Earlier messages were summarized.",
      "/review": "Open Review for recorded file changes.",
    };
    streamTurn(id, "I’ve received your message", replies[text] ?? "The sample response is complete.");
  },
  async rewindMessage(id: string, messageId: string) {
    cancelTurn(id);
    const entry = (journals[id] ?? []).find((event) => event.type === "message" && event.role === "user" && event.message_id === messageId);
    emit(id, { type: "rewind", message_id: messageId });
    emit(id, status("idle"));
    return { text: entry?.blocks?.[0]?.text ?? "" };
  },
  async editMessage(id: string, messageId: string, text: string, attachments: Attachment[] = []) {
    cancelTurn(id);
    emit(id, { type: "rewind", message_id: messageId });
    const blocks = [
      { type: "text", text: text + (attachments.length ? "\n\n[Attached: " + attachments.map((file) => file.name).join(", ") + "]" : "") },
      ...attachments.map((file) => file.data !== undefined ? { type: "attachment", name: file.name, media_type: file.type ?? "image/png", data: file.data } : { type: "attachment", name: file.name, media_type: "text/plain", text: file.text ?? "" }),
    ];
    emit(id, { type: "message", message_id: "user-" + nextDemoId(), role: "user", blocks });
    streamTurn(id, "I’ve received your message", "The sample response is complete.");
  },
  async stop(id: string) {
    cancelTurn(id);
    emit(id, status("stopped"));
    emit(id, status("idle"));
  },
  async answerPermission(id: string, requestId: string, behavior: string, applySuggestion: boolean = false) {
    emit(id, { type: "permission_resolved", request_id: requestId, behavior, apply_suggestion: applySuggestion });
    if (behavior === "allow") {
      emit(id, status("streaming"));
      emit(id, tool("permission-tool", "PowerShell", permissionInput));
      emit(id, result("permission-tool", "No whitespace errors."));
    }
    emit(id, status("idle"));
  },
  async patchSession(id: string, fields: SessionPatch) {
    const row = rows[id];
    Object.assign(row, fields);
    emit(id, { type: "session", ...row });
    return { ...row };
  },
  async deleteSession(id: string) {
    cancelTurn(id);
    delete rows[id];
    delete journals[id];
  },
  async initDemo(store: Store, chat: DemoChat) {
    for (const event of scriptedHistory("idle")) emit(demoId, event);
    emit("logs", turn("log-reply", "assistant", "I’m searching provider fallback logs."));
    emit("logs", status("streaming"));
    emit("notes", turn("notes-reply", "assistant", "Drafted local setup notes."));
    emit("reloaded", { type: "notice", level: "info", text: "Resumed session." });
    await chat.ready;
    if (store.state.activeId === demoId) chat.showPreview("idle");

    const pickerEl = document.getElementById("demo-state");
    if (!pickerEl) return;
    const picker = pickerEl as HTMLSelectElement;
    picker.addEventListener("change", () => {
      const preview = picker.value;
      cancelTurn(demoId);
      if (!rows[demoId]) {
        rows[demoId] = { id: demoId, title: "Refine session status and usage", cwd: currentSettings.default_cwd, provider: "codex", model: "sonnet", effort: "medium", permission_mode: "default", state: "idle" };
      }
      store.dispatch({ type: "ui:remove", session_id: demoId });
      delete journals[demoId];
      for (const event of scriptedHistory(preview)) emit(demoId, event);
      store.dispatch({ type: "ui:session", session: { ...rows[demoId] } });
      store.actions.select(demoId);
      queueMicrotask(() => chat.showPreview(preview));
      if (preview === "streaming") {
        streamTurn(demoId, "I’m checking how the footer wraps with a longer model name", "The footer still fits.", 10000);
      }
    });
  },
};