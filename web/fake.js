const demoId = "demo";
const demoImage = "bridge-preview.png";
const demoImageTool = "mcp__claudebridge-image__generate_image";
const demoImageUrlValue = "data:image/svg+xml," + encodeURIComponent(
  '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 480 270">'
  + '<path fill="#18222d" d="M0 0h480v270H0z"/><circle fill="#ffc67a" cx="350" cy="73" r="28"/>'
  + '<path fill="#40566b" d="M0 210 130 78l82 87 50-50 158 155H0z"/>'
  + '<path fill="#293b4b" d="M0 245 90 160l66 54 179-84 145 91v49H0z"/></svg>'
);
export const demoMediaUrl = (file) => file === demoImage ? demoImageUrlValue : null;
export async function getQuota() {
  return {windows: [
    {used_percent: 3, window_minutes: 300, resets_at: Math.floor(Date.now() / 1000) + 2 * 3600 + 14 * 60},
    {used_percent: 92.4, window_minutes: 10_080, resets_at: Math.floor(Date.now() / 1000) + 5 * 86400 + 3 * 3600}
  ]};
}
const now = () => Date.now() / 1000;
const rows = new Map([
  [demoId, {id: demoId, title: "Refine session status and usage", cwd: "D:\\Work\\ClaudeBridge",
    provider: "codex", model: "sonnet", effort: "medium", permission_mode: "default", state: "idle",
    branch: "main", display_activity: "Just now", display_date: "Today, Dec 9", cost_usd: 0.084}],
  ["logs", {id: "logs", title: "Summarize provider fallback logs", cwd: "D:\\Work\\LocalRouter",
    provider: "claude", model: "sonnet", effort: "medium", permission_mode: "default", state: "streaming",
    display_activity: "7 min ago"}],
  ["notes", {id: "notes", title: "Draft local setup notes", cwd: "D:\\Work\\ServiceHub",
    provider: "claude", model: "haiku", effort: "low", permission_mode: "plan", state: "idle",
    display_activity: "Yesterday"}],
  ["reloaded", {id: "reloaded", title: "Continue after bridge restart", cwd: "D:\\Work\\ClaudeBridge",
    provider: "omniroute", model: "sonnet", effort: "medium", permission_mode: "default", state: "stopped",
    display_activity: "Yesterday"}]
]);
const journals = new Map();
const listeners = new Map();
const timers = new Map();
let nextId = 0;
let settings = {
  default_cwd: rows.get(demoId).cwd, default_provider: "codex", default_model: "sonnet",
  default_effort: "medium", default_permission_mode: "default"
};

const context = {
  used: 79400, window: 128000, percent: 62,
  branch: "main", instructions: ["AGENTS.md"], memory_files: ["session-conventions.md", "provider-routing.md"],
  tools: ["PowerShell", "Bash", "Edit", "Write"],
  categories: [
    {name: "Messages", tokens: 32000, percent: 25},
    {name: "Tool results", tokens: 20500, percent: 16},
    {name: "System instructions", tokens: 12800, percent: 10},
    {name: "Memory", tokens: 7700, percent: 6},
    {name: "Tools and skills", tokens: 6400, percent: 5},
    {name: "Available", tokens: 48600, percent: 38}
  ]
};
const todos = [
  {content: "Trace usage events", status: "completed"},
  {content: "Update footer layout", status: "in_progress"},
  {content: "Check narrow widths", status: "pending"}
];
const filePath = "mods/provider-picker/hooks/band.ts";
const permissionInput = {command: "git diff --check -- " + filePath};
const usage = {cost_usd: 0.084, last_cost_usd: 0.012, duration_s: 266, finished_at: Date.now() / 1000, provider: "codex", model: "gpt-6.1-terra", input_tokens: 2100, output_tokens: 180};

const turn = (message_id, role, text, display_time) =>
  ({type: "message", message_id, role, blocks: [{type: "text", text}], display_time});
const tool = (id, name, input) => ({type: "tool_use", tool_use_id: id, name, input});
const result = (id, content, is_error = false) => ({type: "tool_result", tool_use_id: id, content, is_error});
const status = (state) => ({type: "status", state});

function emit(id, event) {
  const row = rows.get(id);
  const journal = journals.get(id) ?? [];
  const entry = {...event, session_id: id, seq: (journal.at(-1)?.seq ?? 0) + 1};
  journal.push(entry);
  journals.set(id, journal);
  if (event.type === "status") row.state = event.state;
  if (event.type === "usage") row.cost_usd = event.cost_usd;
  for (const listener of listeners.get(id) ?? []) listener(entry);
}

function cancelTurn(id) {
  for (const timer of timers.get(id) ?? []) clearTimeout(timer);
  timers.delete(id);
}

function streamTurn(id, opening, completion, hold = 2400) {
  cancelTurn(id);
  const key = "reply-" + ++nextId;
  emit(id, status("requesting"));
  const advance = [
    setTimeout(() => {
      emit(id, status("streaming"));
      emit(id, {type: "thinking_delta", message_id: key, block: 0, text: "Checking session state."});
      emit(id, {type: "text_delta", message_id: key, block: 1, text: opening});
    }, 220),
    setTimeout(() => emit(id, {type: "text_delta", message_id: key, block: 1, text: "…"}), 900),
    setTimeout(() => {
      emit(id, {type: "message", message_id: key, role: "assistant", blocks: [
        {type: "thinking", thinking: "Checking session state."}, {type: "text", text: opening + ". " + completion}
      ]});
      emit(id, {type: "usage", ...usage});
      emit(id, status("idle"));
      timers.delete(id);
    }, hold)
  ];
  timers.set(id, advance);
}

function scriptedHistory(preview) {
  const events = [
    {type: "session", ...rows.get(demoId)},
    turn("user-1", "user", "Show the active provider and last request cost in the session footer. Keep the footer readable when the window gets narrow.", "9:41 AM"),
    turn("assistant-1", "assistant", "I’ll trace where `session.append` records usage, then update the footer from the same session data.\n\n- **Provider** comes from the active session.\n- **Last cost** stays blank until a request reports cost.", "9:41 AM")
  ];
  const tools = [
    [tool("powershell", "PowerShell", {command: "Get-ChildItem .\\mods\\provider-picker\\hooks -Name"}),
      result("powershell", "band.ts\nbridge.ts\nmodel.ts\nprovider.ts")],
    [tool("bash", "Bash", {command: "rg -n 'session\\.append|lastCost' mods/provider-picker/hooks"}),
      result("bash", "mods/provider-picker/hooks/model.ts:91:  session.append(record);\nmods/provider-picker/hooks/band.ts:124:  const lastCost = usage.lastCost;")]
  ];
  // The model may repeat a failing call; identical calls fold into one card.
  if (preview === "tools") for (const id of ["bash-error", "bash-error-2", "bash-error-3"]) tools.push([
    tool(id, "Bash", {command: "jq '.usage' samples/session.json"}),
    result(id, "/usr/bin/bash: line 1: jq: command not found", true)
  ]);
  tools.push([
    tool("edit", "Edit", {file_path: filePath, old_string: "const model = session.model;\nconst label = model;\nreturn renderFooter(label, usage);",
      new_string: "const model = session.model;\nconst label = session.provider + ' · ' + model;\nusage.lastCost ??= '—';\nreturn renderFooter(label, usage);"}),
    result("edit", "Updated band.ts")
  ]);
  if (preview === "diffs") tools.push([
    tool("write", "Write", {file_path: "mods/provider-picker/hooks/format-cost.ts",
      content: "export function formatCost(value?: number) {\n  return value == null ? '—' : '$' + value.toFixed(3);\n}"}),
    result("write", "Created format-cost.ts")
  ]);
  tools.push([
    tool("demo-image", demoImageTool, {prompt: "An illustrated mountain landscape at sunset"}),
    result("demo-image", [{type: "text", text: "Image generated for the demo."}])
  ]);
  for (const [entry, output] of tools) {
    events.push({type: "message", message_id: "assistant-tool-" + entry.tool_use_id, role: "assistant",
      blocks: [{type: "tool_use", id: entry.tool_use_id, name: entry.name, input: entry.input}]}, entry, output);
  }
  events.push({type: "media", tool_use_id: "demo-image", name: demoImageTool, file: demoImage});
  events.push(
    turn("user-2", "user", "When it wraps, keep the model and effort together.", "9:44 AM"),
    turn("assistant-2", "assistant", "Updated the footer to keep **model and effort** together. Provider and last cost can wrap to the next row.", "9:44 AM"),
    {type: "usage", ...usage},
    {type: "context", ...context, compacted_at: now() - 12 * 60},
    status("idle")
  );
  if (preview === "todo") events.push({type: "todos", items: todos});
  if (preview === "permission") events.push(
    status("waiting_permission"),
    {type: "permission_request", request_id: "demo-permission", name: "PowerShell", input: permissionInput,
      description: "Check the working copy for whitespace errors.", suggestions: [{type: "addRules"}]}
  );
  if (preview === "provider") events.push(
    {type: "error", code: "provider_unavailable", text: "Provider unavailable. Codex is temporarily down."},
    status("error")
  );
  else events.push({type: "notice", level: "limit", text: "Approaching weekly usage limit",
    resets_at: "2026-12-11T15:00:00+08:00"});
  return events;
}

export async function listSessions() {
  return [...rows.values()].map((row) => ({...row}));
}

export async function listSkills() {
  return [{name: "impeccable", description: "Design, polish and audit the interface"}];
}

const freeStrategy = [
  "Only qualified routes assigned to this tier are used; no paid fallback or different model.",
  "Verified-free routes rank ahead of assumed-free routes; assumed routes require the Smart opt-in.",
  "Within each pricing group, routes rank by recent reliability, then median latency.",
  "Cooled or unavailable routes are skipped. Active tool turns stay pinned to their route.",
  "A limit or connection failure before the answer starts moves the request to the next route."
];
const freeTiers = [
  {id: "freemodels-light", label: "Light", available: true, routes: [
    {router: "omniroute", model_id: "openrouter/liquid/lfm-3.1.7b:free", upstream_id: "openrouter",
      pricing: "verified", assumed: false, recent_success_rate: 1, median_latency_ms: 1022}
  ]},
  {id: "freemodels-standard", label: "Standard", available: true, routes: [
    {router: "omniroute", model_id: "nvidia/nvidia/nemotron-3.5-super-vl-120b-a12b", upstream_id: "nvidia",
      pricing: "assumed", assumed: true, recent_success_rate: 0.8, median_latency_ms: 788}
  ]},
  {id: "freemodels-heavy", label: "Heavy", available: true, routes: []},
  {id: "freemodels-extreme", label: "Extreme", available: false, routes: []}
];
const freeCandidates = [
  {router: "omniroute", model_id: "openrouter/nvidia/nemotron-3.5-super-vl:free", upstream_id: "openrouter",
    tier: "heavy", available: true, free_verified: true, smart_eligible: true},
  {router: "omniroute", model_id: "openrouter/meta/llama-free:free", upstream_id: "openrouter",
    tier: "standard", available: true, free_verified: false, smart_eligible: false},
  {router: "freellmapi", model_id: "groq/llama-3.3-70b", upstream_id: "groq",
    tier: "light", available: true, free_verified: false, smart_eligible: false}
];
const freeNamed = [
  {id: "freemodels-gpt-6-3-astra", label: "GPT-6.3 Astra", tier: "extreme", available: false, pinned: true, routes: []},
  {id: "freemodels-claude-opus-5-5", label: "Claude Opus 5.5", tier: "heavy", available: true, pinned: true, routes: []},
  {id: "freemodels-gemini-4-neon", label: "Gemini Neon", tier: "extreme", available: false, pinned: true, routes: [
    {router: "freellmapi", model_id: "gemini-4-neon", status: "Exact model not verified"}]},
  {id: "freemodels-qwen4", label: "Qwen4", tier: null, available: false, pinned: true, routes: []},
  {id: "freemodels-nemotron-3-5-super-vl", label: "Nemotron 3 5 Super VL", tier: "heavy", available: true, pinned: false, routes: [
    {router: "omniroute", model_id: "openrouter/nvidia/nemotron-3.5-super-vl:free", status: "Ready"}]},
  {id: "freemodels-llama-3-3-70b", label: "Llama 3 3 70B", tier: "light", available: false, pinned: false, routes: [
    {router: "freellmapi", model_id: "groq/llama-3.3-70b", status: "Exact model not verified"}]}
];
const TIER_RANK = {extreme: 0, heavy: 1, standard: 2, light: 3};
// Tiers, then pinned, then unpinned named models; available first, then extreme to light.
const freeModelList = () => [
  ...freeTiers.map((tier) => ({id: tier.id, label: tier.label, available: tier.available, tier: tier.id.slice(11), group: 0})),
  ...freeNamed.map((model) => ({...model, group: model.pinned ? 1 : 2}))
].sort((a, b) => a.group - b.group || Number(!a.available) - Number(!b.available)
  || (TIER_RANK[a.tier] ?? 4) - (TIER_RANK[b.tier] ?? 4) || a.label.localeCompare(b.label));
const freeUnavailable = () => freeModelList().filter((model) => !model.available).map((model) => model.id);
let freePreviewCount = 0;
let freeRunCount = 0;
const freeImports = new Map();
const freeBenchmarkPreviews = new Map();
const freeRuns = new Map();

export async function listProviders() {
  return [
    {id: "freemodels", label: "FreeModels", models: freeModelList().filter((model) => model.group < 2).map((model) => model.id),
      model_labels: Object.fromEntries(freeModelList().map((model) => [model.id, model.label])),
      model_groups: Object.fromEntries(freeModelList().map((model) => [model.id, model.group])),
      unavailable_models: freeUnavailable()},
    {id: "codex", label: "Codex", usable: true, models: ["haiku", "sonnet", "opus", "fable"], model_labels: {haiku: "Light · gpt-5.6-terra", sonnet: "Standard · gpt-6.1-sol", opus: "Heavy · gpt-6.2-sol", fable: "Extreme · gpt-6.2-sol"}},
    {id: "claude", label: "Claude", models: ["haiku", "sonnet", "opus", "fable"], model_labels: {haiku: "Light · claude-haiku-5-5", sonnet: "Standard · claude-sonnet-5-5", opus: "Heavy · claude-opus-5-5", fable: "Extreme · claude-fable-5-2"}},
    {id: "freellmapi", label: "FreeLLMAPI", selectable: false, models: ["haiku", "sonnet", "opus", "fable"], model_labels: {haiku: "Light · combo/light", sonnet: "Standard · combo/standard", opus: "Heavy · combo/heavy", fable: "Extreme · combo/extreme"}},
    {id: "omniroute", label: "OmniRoute", selectable: false, models: ["haiku", "sonnet", "opus", "fable"], model_labels: {haiku: "Light · combo/light", sonnet: "Standard · combo/standard", opus: "Heavy · combo/heavy", fable: "Extreme · combo/extreme"}},
  ];
}

const freeDisabled = [{router: "omniroute", model_id: "openrouter/demo/disabled:free", upstream_id: "openrouter",
  tier: "light", available: false, free_verified: false, smart_eligible: false}];

export async function getFreeModels(includeDisabled = false) {
  const candidates = [...freeCandidates, ...(includeDisabled ? freeDisabled : [])];
  const sources = ["omniroute", "freellmapi"].map((router) => ({router,
    available: freeCandidates.filter((row) => row.router === router).length,
    disabled: includeDisabled ? freeDisabled.filter((row) => row.router === router).length : 0}));
  return {sources, admin_login: freeAdminLogin, tiers: freeTiers.map((tier) => ({...tier, routes: (tier.routes ?? []).map((route) => ({...route}))})),
    strategy: [...freeStrategy], named_strategy: [...freeStrategy], candidates: candidates.map((row) => ({...row})),
    named_models: freeModelList().filter((model) => model.group > 0).map((model) => ({...model, smart_routes: [], routes: model.routes.map((route) => ({...route}))}))};
}

let freeAdminLogin = false;
export async function putFreeModelsAdmin() {
  freeAdminLogin = true;
  return {admin_login: true};
}

export async function enableFreeModelsRoute() {
  return {result: "enabled"};
}

export async function putFreeModelsPinned(id, pinned) {
  const model = freeNamed.find((item) => item.id === id);
  if (model) model.pinned = pinned;
  return {models: freeModelList()};
}

export async function putFreeModelsEvidence(evidence) {
  const row = freeCandidates.find((item) => item.router === evidence.router && item.model_id === evidence.model_id
    && item.upstream_id === evidence.upstream_id);
  const tier = freeTiers.find((item) => item.id === "freemodels-" + evidence.tier);
  if (tier) tier.available = true;
  if (row) {
    row.tier = evidence.tier;
    row.free_verified = true;
    row.smart_eligible = true;
    return {...row};
  }
  return {router: evidence.router, model_id: evidence.model_id, upstream_id: evidence.upstream_id,
    tier: evidence.tier, available: true, free_verified: true, smart_eligible: true};
}

export async function previewFreeModelsImport(router, csv, _options = {}) {
  if (!router) throw new Error("Choose a router.");
  if (!csv || !csv.trim()) throw new Error("The import is empty.");
  const lines = csv.trim().split(/\r?\n/);
  const rows = Math.max(0, lines.length - 1);
  const matching = Math.min(rows, 2);
  const counts = {matching, unmatched: rows - matching, invalid: 0};
  const previewId = "demo-import-" + ++freePreviewCount;
  freeImports.set(previewId, counts);
  return {preview_id: previewId, ...counts};
}

export async function importFreeModels(previewId) {
  const counts = freeImports.get(previewId);
  if (!counts) throw new Error("The preview is expired or unknown.");
  freeImports.delete(previewId);
  return {...counts};
}

export async function previewFreeModelsBenchmark(routes, maxRequests, timeoutSeconds) {
  if (maxRequests != null && (!Number.isInteger(maxRequests) || maxRequests < 2 || maxRequests > 200)) {
    throw new Error("max_requests must be an integer from 2 to 200.");
  }
  if (!routes.length) routes = (await getFreeModels()).candidates.filter((row) => !row.smart_eligible && row.upstream_id);
  if (!Number.isInteger(timeoutSeconds) || timeoutSeconds < 1 || timeoutSeconds > 600) {
    throw new Error("timeout_seconds must be an integer from 1 to 600.");
  }
  const previewId = "demo-benchmark-" + ++freePreviewCount;
  const fullSweep = maxRequests == null;
  const scheduled = fullSweep ? routes : routes.slice(0, Math.floor(maxRequests / 2));
  const requestCeiling = scheduled.length * (fullSweep ? 4 : 2);
  const coverage = freeTiers.map(({id, label, available}) => ({id, label, reasons: [],
    status: available ? "Ready" : "No matching route in available catalogs"}));
  freeBenchmarkPreviews.set(previewId, {routes: scheduled, max_requests: requestCeiling});
  return {preview_id: previewId, eligible: scheduled, excluded: [], coverage, full_sweep: fullSweep,
    parallel: 4, deferred: routes.length - scheduled.length, max_generation_requests: requestCeiling};
}

export async function startFreeModelsBenchmark(previewId) {
  const preview = freeBenchmarkPreviews.get(previewId);
  if (!preview) throw new Error("The preview is expired or unknown.");
  freeBenchmarkPreviews.delete(previewId);
  const id = "demo-bench-" + ++freeRunCount;
  const run = {id, state: "running", attempted: 0, max_requests: preview.max_requests, results: [],
    planned_routes: preview.routes.length, routes: [...preview.routes], timers: []};
  freeRuns.set(id, run);
  const step = () => {
    if (run.state !== "running") return;
    const route = run.routes.shift();
    if (!route || run.attempted + 2 > run.max_requests) {
      if (run.state === "running") run.state = "completed";
      return;
    }
    run.attempted += 2;
    const passed = run.results.length % 3 !== 2;
    run.results.push({router: route.router, model_id: route.model_id, upstream_id: route.upstream_id,
      passed, tool_call: passed, tool_result: passed, attempts: 2,
      first_ms: passed ? 320 + run.results.length * 45 : null,
      total_ms: passed ? 940 + run.results.length * 90 : null,
      rate_limited: false, cooldown_until: null,
      error: passed ? null : "The demo route did not return the requested tool call."});
    run.timers.push(setTimeout(step, 500));
  };
  run.timers.push(setTimeout(step, 500));
  return {id};
}

function freeRunSnapshot(run) {
  return {id: run.id, state: run.state, attempted: run.attempted, max_requests: run.max_requests,
    planned_routes: run.planned_routes, parallel: 4, results: run.results.map((result) => ({...result}))};
}

export async function getFreeModelsBenchmark(id) {
  const run = freeRuns.get(id);
  if (!run) throw new Error("Unknown benchmark.");
  return freeRunSnapshot(run);
}

export async function cancelFreeModelsBenchmark(id) {
  const run = freeRuns.get(id);
  if (!run) throw new Error("Unknown benchmark.");
  if (run.state === "running") run.state = "cancelled";
  for (const timer of run.timers) clearTimeout(timer);
  run.timers = [];
  return freeRunSnapshot(run);
}

export async function listHistory() {
  return [
    {id: "demo-1", cwd: "D:\\Work\\ClaudeBridge", title: "Fix the context window clamp for routers", modified: Date.now() / 1000 - 3600, provider: "codex", model: "sonnet"},
    {id: "demo-2", cwd: "D:\\Work\\ServiceHub", title: "Add a health check to the hub", modified: Date.now() / 1000 - 86400, provider: "freemodels", model: "freemodels-standard"}
  ];
}

export async function deleteHistory() {}

let searchOn = true;
export async function listMcp() {
  return {servers: [{id: "search", name: "Web search", description: "Search the web through FreeLLMAPI or OmniRoute.",
    enabled: searchOn, providers: ["freellmapi", "omniroute"], ready: true, problem: null}]};
}

export async function setMcp(id, enabled) {
  searchOn = enabled;
  return listMcp();
}

const demoTiers = {opus: "auto/smart", sonnet: "auto/coding", haiku: "auto/fast", fable: "auto/smart"};
const demoConnections = [
  {id: "codex", name: "Codex", kind: "codex", ready: true, signing_in: false, tiers: true, models: ["gpt-6.1-terra", "gpt-6.2-sol"], old: ["gpt-5.6-terra"], recommended: {haiku: "gpt-6.1-terra", sonnet: "gpt-6.1-terra", opus: "gpt-6.2-sol", fable: "gpt-6.2-sol"},
    opus: "gpt-6.2-sol", sonnet: "gpt-6.1-terra", haiku: "gpt-6.1-terra", fable: "gpt-6.2-sol"},
  {id: "claude", name: "Claude", kind: "claude", ready: true, tiers: true, models: ["claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5", "claude-fable-5-2"], old: ["claude-opus-4-1"], recommended: {haiku: "claude-haiku-5-5", sonnet: "claude-sonnet-5-5", opus: "claude-opus-5-5", fable: "claude-fable-5-2"},
    opus: "claude-opus-5-5", sonnet: "claude-sonnet-5-5", haiku: "claude-haiku-5-5", fable: "claude-fable-5-2"},
  {id: "freellmapi", name: "FreeLLMAPI", kind: "router", ready: false, has_key: false, tiers: true, url: "http://router.local:29652", window: 128000, ...demoTiers},
  {id: "omniroute", name: "OmniRoute", kind: "router", ready: true, has_key: true, tiers: true, url: "http://router.local:29651", window: 180000, ...demoTiers},
  {id: "minimax", name: "MiniMax API", kind: "key", ready: false, has_key: false, tiers: true, url: "https://api.minimax.io/anthropic", window: 1000000,
    opus: "MiniMax-M4", sonnet: "MiniMax-M4", haiku: "MiniMax-M3.1-Flash", fable: "MiniMax-M4"},
  {id: "deepseek", name: "DeepSeek API", kind: "key", ready: false, has_key: false, tiers: true, url: "https://api.deepseek.com/anthropic", window: 1000000,
    opus: "deepseek-flash", sonnet: "deepseek-flash", haiku: "deepseek-flash", fable: "deepseek-flash"},
  {id: "openai", name: "OpenAI API", kind: "key", ready: false, has_key: false, tiers: true, url: "https://api.openai.com", window: 200000,
    opus: "gpt-6.2-sol", sonnet: "gpt-6.1-sol", haiku: "gpt-5.6-terra", fable: "gpt-6.2-sol"},
  {id: "anthropic", name: "Anthropic API", kind: "key", ready: false, has_key: false, tiers: true, url: "https://api.anthropic.com", window: null,
    opus: "claude-opus-5-5", sonnet: "claude-sonnet-5-5", haiku: "claude-haiku-5-5", fable: "claude-fable-5-2"},
];

export async function listConnections() {
  return {providers: demoConnections.map((row) => ({...row}))};
}

export async function saveConnection(id, {key, ...fields}) {
  const row = demoConnections.find((entry) => entry.id === id);
  Object.assign(row, fields, key ? {has_key: true, ready: true} : {});
  return {...row};
}

export async function deleteConnection(id) {
  Object.assign(demoConnections.find((entry) => entry.id === id), {has_key: false, ready: false});
}

export async function listModels() {
  return {models: ["auto/smart", "auto/coding", "auto/fast"]};
}

export async function modelUpdates(id) {
  if (id === "deepseek") return {checked: true, models: ["deepseek-flash", "deepseek-pro"], old: ["deepseek-chat"], recommended: {}, updates: {}};
  if (id === "minimax") return {checked: false, models: ["MiniMax-M4", "MiniMax-M3.1-Flash"], old: [], recommended: {}, updates: {}};
  return {checked: true, models: id === "claude" || id === "anthropic" ? ["claude-haiku-5-5", "claude-sonnet-5-5", "claude-sonnet-5-6", "claude-opus-5-5", "claude-fable-5-2"] : ["gpt-6.1-terra", "gpt-6.2-terra", "gpt-6.2-sol"],
    old: id === "claude" || id === "anthropic" ? ["claude-opus-4-1"] : ["gpt-5.6-terra"], recommended: {},
    updates: id === "claude" || id === "anthropic" ? {sonnet: "claude-sonnet-5-6"} : {haiku: "gpt-6.2-terra"}};
}

export async function codexLogin() {
  return {signing_in: true};
}

export async function claudeLogin() {
  return {opened: true};
}

export async function stopBridge() { return {start: "claudebridge://start"}; }

export async function restartBridge() {}

export async function updateStatus() { return {available: false, message: "Up to date (version demo)."}; }

export async function applyUpdate() {}

export async function updateLog() { return {log: ""}; }

export async function testRoute() {
  return {ok: true, message: "Demo data."};
}

export async function pickFolder() {
  return {path: "D:\Work\ClaudeBridge"};
}

export async function getSettings() {
  return {...settings};
}

export async function putSettings(fields) {
  settings = {...settings, ...fields};
  return getSettings();
}

export async function createSession(fields) {
  if (fields.provider === "freellmapi") throw new Error("FreeLLMAPI: not set up. Run setup.bat routers.");
  const id = "session-" + ++nextId;
  const row = {...fields, id, title: "New session", state: "idle", last_activity: now()};
  rows.set(id, row);
  emit(id, {type: "session", ...row});
  return {...row};
}

export async function unqueue(id) {
  emit(id, {type: "waiting", items: []});
}

export async function steer(id) {
  emit(id, {type: "waiting", items: []});
}

export async function sendMessage(id, text, attachments, queue) {
  if (queue !== undefined) return emit(id, {type: "waiting", items: [{id: "w1", text, mode: queue ? "queue" : "steer"}]});
  const row = rows.get(id);
  if (row.state === "stopped" || row.state === "error") {
    await new Promise((resolve) => setTimeout(resolve, 1400));
    if (rows.get(id) !== row) throw new Error("Session not found.");
  }
  if (text === "/compact") emit(id, {type: "context", ...context, compacted_at: now()});
  const replies = {
    "/help": "Try /context, /compact or /review.",
    "/context": "Context usage is available in the right panel.",
    "/compact": "Earlier messages were summarized.",
    "/review": "Open Review for recorded file changes."
  };
  streamTurn(id, "I’ve received your message", replies[text] ?? "The sample response is complete.");
}

export async function rewindMessage(id, messageId) {
  cancelTurn(id);
  const entry = (journals.get(id) ?? []).find((event) => event.type === "message" && event.role === "user" && event.message_id === messageId);
  emit(id, {type: "rewind", message_id: messageId});
  emit(id, status("idle"));
  return {text: entry?.blocks?.[0]?.text ?? ""};
}

export async function editMessage(id, messageId, text, attachments = []) {
  cancelTurn(id);
  emit(id, {type: "rewind", message_id: messageId});
  const blocks = [
    {type: "text", text: text + (attachments.length ? "\n\n[Attached: " + attachments.map((file) => file.name).join(", ") + "]" : "")},
    ...attachments.map((file) => file.data !== undefined
      ? {type: "attachment", name: file.name, media_type: file.type ?? "image/png", data: file.data}
      : {type: "attachment", name: file.name, media_type: "text/plain", text: file.text ?? ""})
  ];
  emit(id, {type: "message", message_id: "user-" + ++nextId, role: "user", blocks});
  streamTurn(id, "I’ve received your message", "The sample response is complete.");
}

export async function stop(id) {
  cancelTurn(id);
  emit(id, status("stopped"));
  emit(id, status("idle"));
}

export async function answerPermission(id, requestId, behavior, applySuggestion) {
  emit(id, {type: "permission_resolved", request_id: requestId, behavior, apply_suggestion: applySuggestion});
  if (behavior === "allow") {
    emit(id, status("streaming"));
    emit(id, tool("permission-tool", "PowerShell", permissionInput));
    emit(id, result("permission-tool", "No whitespace errors."));
  }
  emit(id, status("idle"));
}

export async function patchSession(id, fields) {
  const row = rows.get(id);
  Object.assign(row, fields);
  emit(id, {type: "session", ...row});
  return {...row};
}

export async function deleteSession(id) {
  cancelTurn(id);
  rows.delete(id);
  journals.delete(id);
}

export function openEvents(id, lastSeq, onEvent, onState) {
  let closed = false;
  const group = listeners.get(id) ?? new Set();
  listeners.set(id, group);
  queueMicrotask(() => {
    if (closed) return;
    onState?.("open");
    for (const event of journals.get(id) ?? []) {
      if (event.seq > (lastSeq ?? 0)) onEvent(event);
    }
    if (!closed) group.add(onEvent);
  });
  return () => {
    closed = true;
    group.delete(onEvent);
    if (!group.size && listeners.get(id) === group) listeners.delete(id);
  };
}

export async function initDemo(store, chat) {
  for (const event of scriptedHistory("idle")) emit(demoId, event);
  emit("logs", turn("log-reply", "assistant", "I’m searching provider fallback logs."));
  emit("logs", status("streaming"));
  emit("notes", turn("notes-reply", "assistant", "Drafted local setup notes."));
  emit("reloaded", {type: "notice", level: "info", text: "Resumed session."});
  await chat.ready;
  if (store.state.activeId === demoId) chat.showPreview("idle");

  const picker = document.getElementById("demo-state");
  picker.addEventListener("change", () => {
    const preview = picker.value;
    cancelTurn(demoId);
    if (!rows.has(demoId)) {
      rows.set(demoId, {id: demoId, title: "Refine session status and usage", cwd: settings.default_cwd,
        provider: "codex", model: "sonnet", effort: "medium", permission_mode: "default", state: "idle"});
    }
    store.dispatch({type: "ui:remove", session_id: demoId});
    journals.delete(demoId);
    for (const event of scriptedHistory(preview)) emit(demoId, event);
    store.dispatch({type: "ui:session", session: {...rows.get(demoId)}});
    store.actions.select(demoId);
    queueMicrotask(() => chat.showPreview(preview));
    if (preview === "streaming") {
      streamTurn(demoId, "I’m checking how the footer wraps with a longer model name", "The footer still fits.", 10000);
    }
  });
}
