import type { ConnectionFields, Settings, ModelUpdates, Insights, Diagnostics, SandboxFields, SavedSandboxes } from "./types";
import { settings } from "./fake-data";
import { demoConnections } from "./fake-connection-data";

const deleted = new Set<string>();
let searchOn = true;
let sandboxes: SavedSandboxes = {host: "myserver.local", port: 29410, sandboxes: ["projects"], detected: ["projects"]};
export const currentSettings = { ...settings };

export const demoSettings = {
  async getInsights(): Promise<Insights> {
    return {scope: "Demo data", sessions: [{origin: "codex", tool_calls: 4, tool_errors: {}, models: {"gpt-6.1-terra": {messages: 2, input_tokens: 2100, output_tokens: 180, cache_read_input_tokens: 0}}}]};
  },
  async getDiagnostics(): Promise<Diagnostics> {
    return {claude_cli: true, python: true, session_guard: true, transcript_directory: true, mcp_catalog: true, router_model_capabilities: "Demo data", network_probes: "not run"};
  },
  async listHistory() {
    return [
      { id: "demo-1", cwd: "D:\\Work\\ClaudeBridge", title: "Fix the context window clamp for routers", modified: Date.now() / 1000 - 3600, provider: "codex", model: "sonnet" },
      { id: "demo-2", cwd: "D:\\Work\\ServiceHub", title: "Add a health check to the hub", modified: Date.now() / 1000 - 86400, provider: "freemodels", model: "freemodels-standard" },
    ].filter(({ id }) => !deleted.has(id));
  },
  async deleteHistory(id: string) {
    deleted.add(id);
  },
  async listMcp() {
    return { servers: [{ id: "search", name: "Web search", description: "Search the web through FreeRouter.", enabled: searchOn, ready: true, problem: null }] };
  },
  async setMcp(id: string, enabled: boolean) {
    searchOn = enabled;
    return demoSettings.listMcp();
  },
  async listConnections() {
    return { providers: demoConnections.map((row) => ({ ...row })) };
  },
  async saveConnection(id: string, {key, ...fields}: ConnectionFields) {
    const row = demoConnections.find((entry) => entry.id === id);
    if (!row) throw new Error("Connection not found.");
    Object.assign(row, fields, key ? {has_key: true, ready: true} : {});
    return { ...row };
  },
  async deleteConnection(id: string) {
    const row = demoConnections.find((entry) => entry.id === id);
    if (row) Object.assign(row, { has_key: false, ready: false });
  },
  async listModels() {
    return { models: ["auto/smart", "auto/coding", "auto/fast"] };
  },
  async modelUpdates(id: string): Promise<ModelUpdates> {
    if (id === "deepseek") return { checked: true, models: ["deepseek-flash", "deepseek-pro"], old: ["deepseek-chat"], recommended: {}, updates: {} };
    if (id === "minimax") return { checked: false, models: ["MiniMax-M4", "MiniMax-M3.1-Flash"], old: [], recommended: {}, updates: {} };
    return {
      checked: true,
      models: id === "claude" || id === "anthropic" ? ["claude-haiku-5-5", "claude-sonnet-5-5", "claude-sonnet-5-6", "claude-opus-5-5", "claude-fable-5-2"] : ["gpt-6.1-terra", "gpt-6.2-terra", "gpt-6.2-sol"],
      old: id === "claude" || id === "anthropic" ? ["claude-opus-4-1"] : ["gpt-5.6-terra"],
      recommended: {},
      updates: id === "claude" || id === "anthropic" ? { sonnet: "claude-sonnet-5-6" } : { haiku: "gpt-6.2-terra" },
    };
  },
  async codexLogin() {
    return { signing_in: true };
  },
  async claudeLogin() {
    return { opened: true };
  },
  async stopBridge() {
    return { start: "claudebridge://start" };
  },
  async restartBridge() {},
  async updateStatus() {
    return { available: false, message: "Up to date (version demo)." };
  },
  async applyUpdate() {},
  async updateLog() {
    return { log: "" };
  },
  async testRoute() {
    return { ok: true, message: "Demo data." };
  },
  async pickFolder(start: string, name?: string) {
    const path = name ? `${start}/${name}` : start.startsWith("/projects") ? start : "/projects";
    const names = path === "/projects" ? ["claude-bridge", "notes", "website"] : [];
    return { path: null, listing: { path, parent: path === "/projects" ? null : path.slice(0, path.lastIndexOf("/")),
      folders: names.map((each) => ({ name: each, path: `${path}/${each}` })) } };
  },
  async listSandboxes() {
    return { ...sandboxes, key: "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIDemoDemoDemoDemoDemoDemoDemoDemoDemoDemoDemo claude-bridge" };
  },
  async addSandbox({ host, port, sandbox }: SandboxFields) {
    return sandboxes = { ...sandboxes, host, port, sandboxes: [...new Set([...sandboxes.sandboxes, sandbox])] };
  },
  async removeSandbox(name: string) {
    return sandboxes = { ...sandboxes, sandboxes: sandboxes.sandboxes.filter((each) => each !== name) };
  },
  async setUpSandbox() {
    await new Promise((resolve) => setTimeout(resolve, 1500));
    return { claude: "2.1.348" };
  },
  async signOut() {},
  async changePassword() {},
  async getSettings() {
    return { ...currentSettings, server: true };
  },
  async putSettings(fields: Partial<Settings>) {
    Object.assign(currentSettings, fields);
    return demoSettings.getSettings();
  },
};
