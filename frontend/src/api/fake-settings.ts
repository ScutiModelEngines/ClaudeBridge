import type { ApiEntry, McpFields, McpHealth, McpServer, MarketServer, ConnectionFields, Settings, ModelUpdates, Insights, Diagnostics, SshConnections, SshFields } from "./types";
import { settings } from "./fake-data";
import { demoConnections } from "./fake-connection-data";

const deleted = new Set<string>();
let mcpServers: McpServer[] = [
  { id: "search", group: "built-in", name: "Web search", description: "Search the web through FreeRouter.", enabled: true, ready: true, problem: null },
  { id: "roblox-studio", group: "preset", name: "Roblox Studio", description: "Read and change any place you can open in Studio: scripts, models, Luau code and playtests.", enabled: false, ready: true, problem: null },
];
const demoMcp = (id: string, fields: McpFields): McpServer => {
  const { accounts, secrets, ...rest } = fields;
  const names = accounts ? [...new Set(accounts.flatMap((account) => Object.keys(account.secrets)))] : Object.keys(secrets ?? {});
  return { ...rest, id, group: "own", name: id, secrets: names, strategy: fields.strategy,
    accounts: accounts?.map((account) => ({ name: account.name, secrets: Object.keys(account.secrets) })),
    description: fields.url || [fields.command, ...fields.args ?? []].join(" "), enabled: true, ready: true, problem: null };
};
const forgeSandbox = { host: "", port: 29410, user: "", folder: "/workspace" };
let sandboxes: SshConnections = {
  connections: [{ ...forgeSandbox, name: "projects", alias: "forge-projects", forge: true, detected: true },
    { name: "workstation", host: "workstation.local", port: 22, user: "me", folder: "/home/me/projects", alias: "", forge: false, detected: false }],
  hosts: ["forge-projects", "laptop"],
  key: "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIDemoDemoDemoDemoDemoDemoDemoDemoDemoDemoDemo claude-bridge",
};
const demoConnection = (fields: SshFields) => ({ ...fields, forge: fields.folder === "/workspace", detected: false });
const marketServers: MarketServer[] = [
  { repo: "modelcontextprotocol/servers", name: "modelcontextprotocol/servers", url: "https://github.com/modelcontextprotocol/servers", description: "Reference servers such as files, fetch and git.", category: "Reference", flags: ["🎖️", "🐍", "🏠"] },
  { repo: "github/github-mcp-server", name: "github/github-mcp-server", url: "https://github.com/github/github-mcp-server", description: "GitHub repositories, issues and pull requests.", category: "Developer Tools", flags: ["🏎️", "☁️"] },
  { repo: "example/notes-mcp", name: "example/notes-mcp", url: "https://github.com/example/notes-mcp", description: "Demo notes server for the offline catalog.", category: "Knowledge & Memory", flags: ["📇", "🏠"] },
];
const marketPage = (q = "", category = "") => {
  const tokens = q.toLowerCase().split(/\s+/).filter(Boolean);
  const servers = marketServers.filter((each) => (!category || each.category === category)
    && tokens.every((token) => `${each.name} ${each.description} ${each.category}`.toLowerCase().includes(token)));
  return { categories: [...new Set(marketServers.map((each) => each.category))].sort(), servers, total: servers.length, fetched_at: "2026-12-29T00:00:00+00:00" };
};
const apiEntries: ApiEntry[] = [
  { name: "Cat Facts", url: "https://catfact.ninja/", description: "Random cat facts", auth: "No", https: "Yes", cors: "Yes", category: "Animals" },
  { name: "The Cat API", url: "https://docs.thecatapi.com/", description: "Pictures of cats from Tumblr", auth: "apiKey", https: "Yes", cors: "No", category: "Animals" },
  { name: "Open-Meteo", url: "https://open-meteo.com/", description: "Free weather forecast API", auth: "No", https: "Yes", cors: "Yes", category: "Weather" },
];
const apiMarketPage = (q = "", category = "", auth = "") => {
  const tokens = q.toLowerCase().split(/\s+/).filter(Boolean);
  const apis = apiEntries.filter((each) => (!category || each.category === category) && (!auth || each.auth === auth)
    && tokens.every((token) => `${each.name} ${each.description} ${each.category} ${each.auth}`.toLowerCase().includes(token)));
  return { categories: [...new Set(apiEntries.map((each) => each.category))].sort(),
    auths: [...new Set(apiEntries.map((each) => each.auth))].sort(), apis, total: apis.length, fetched_at: "2026-12-29T00:00:00+00:00" };
};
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
      { id: "demo-2", cwd: "D:\\Work\\ServiceHub", title: "Add a health check to the hub", modified: Date.now() / 1000 - 86400, provider: "freemodels", model: "standard" },
    ].filter(({ id }) => !deleted.has(id));
  },
  async deleteHistory(id: string) {
    deleted.add(id);
  },
  async listMcp() {
    return { servers: mcpServers.map((server) => ({ ...server })) };
  },
  async setMcp(id: string, enabled: boolean) {
    mcpServers = mcpServers.map((server) => server.id === id ? { ...server, enabled } : server);
    return demoSettings.listMcp();
  },
  async addMcp(name: string, fields: McpFields) {
    mcpServers = [...mcpServers, demoMcp(name, fields)];
    return demoSettings.listMcp();
  },
  async changeMcp(id: string, fields: McpFields) {
    mcpServers = mcpServers.map((server) => server.id === id ? { ...demoMcp(id, fields), enabled: server.enabled } : server);
    return demoSettings.listMcp();
  },
  async removeMcp(id: string) {
    mcpServers = mcpServers.filter((server) => server.id !== id);
    return demoSettings.listMcp();
  },
  async checkMcpHealth(id: string): Promise<McpHealth> {
    // Offline: no process starts and no address is reached, so the answer is a fixed demo value.
    await new Promise((resolve) => setTimeout(resolve, 600));
    const server = mcpServers.find((each) => each.id === id);
    const state: McpHealth["state"] = !server || !server.enabled ? "unverified" : server.ready ? "healthy" : "failed";
    return {id, state, checked_at: Math.floor(Date.now() / 1000), reason: state === "healthy" ? null : "did-not-answer"};
  },
  async browseMcp(q: string, category: string) {
    return marketPage(q, category);
  },
  async refreshMcp() {
    return marketPage();
  },
  async browseApis(q: string, category: string, auth: string) {
    return apiMarketPage(q, category, auth);
  },
  async refreshApis() {
    return apiMarketPage();
  },
  async connectMcp(repo: string) {
    const server = marketServers.find((each) => each.repo === repo);
    if (!server) throw new Error("MCP server not found.");
    if (repo === "example/notes-mcp") {
      const fields: McpFields = { kind: "command", command: "npx", args: ["-y", "notes-mcp"], secrets: { NOTES_TOKEN: "" } };
      return { added: false, servers: null, prefill: { name: "notes-mcp", repo, repo_url: server.url, fields } };
    }
    const id = server.name.split("/").pop() ?? "server";
    mcpServers = [...mcpServers, { id, group: "own", name: id, description: server.url, kind: "command", command: "npx", args: ["-y", id], enabled: true, ready: true, problem: null }];
    const { servers } = await demoSettings.listMcp();
    return { added: true, servers, prefill: null };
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
  async rememberFolder(cwd: string) {
    settings.recent_folders = [cwd, ...settings.recent_folders.filter((folder) => folder !== cwd)].slice(0, 10);
    return { folders: settings.recent_folders };
  },
  async listSandboxes() {
    return sandboxes;
  },
  async addSandbox(fields: SshFields) {
    return sandboxes = { ...sandboxes, connections: [...sandboxes.connections, demoConnection(fields)] };
  },
  async changeSandbox(name: string, fields: Omit<SshFields, "name">) {
    return sandboxes = { ...sandboxes, connections: sandboxes.connections.map((each) => each.name === name ? demoConnection({ ...fields, name }) : each) };
  },
  async forgetSandbox() {},
  async checkSandbox() {
    await new Promise((resolve) => setTimeout(resolve, 800));
    return { claude: "2.1.348", npm: true };
  },
  async removeSandbox(name: string) {
    return sandboxes = { ...sandboxes, connections: sandboxes.connections.filter((each) => each.name !== name) };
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
