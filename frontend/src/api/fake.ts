import type { Transport, DemoChat, Attachment, SessionFields, SessionPatch } from "./types";
import type { Store } from "../store/types";
import { demoId, rows, context, permissionInput } from "./fake-data";
import { now, nextDemoId, journals, emit, cancelTurn, streamTurn, turn, tool, result, status, events } from "./fake-events";
import { scriptedHistory } from "./fake-history";
import { freeModels } from "./fake-free-models";
import { demoSettings, currentSettings } from "./fake-settings";
import { demoWorkflow } from "./fake-workflow";

export { demoMediaUrl } from "./fake-data";

export const fake: Transport & { initDemo(store: Store, chat: DemoChat): Promise<void> } = {
  ...freeModels,
  ...demoSettings,
  ...events,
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
  async listSessions() {
    return Object.values(rows).map((row) => ({ ...row }));
  },
  async listSkills() {
    return [{ name: "impeccable", description: "Design, polish and audit the interface" }];
  },
  async createSession(fields: SessionFields) {
    if (fields.provider === "freellmapi") throw new Error("FreeLLMAPI: not set up. Run setup.bat routers.");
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