import type { SessionRow } from "./types";

export const demoId = "demo";
export const demoImage = "bridge-preview.png";
export const demoImageTool = "mcp__claudebridge-image__generate_image";
export const demoImageUrlValue =
  "data:image/svg+xml," +
  encodeURIComponent(
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 480 270">' +
    '<path fill="#18222d" d="M0 0h480v270H0z"/><circle fill="#ffc67a" cx="350" cy="73" r="28"/>' +
    '<path fill="#40566b" d="M0 210 130 78l82 87 50-50 158 155H0z"/>' +
    '<path fill="#293b4b" d="M0 245 90 160l66 54 179-84 145 91v49H0z"/></svg>'
  );

export const demoMediaUrl = (file: string): string | null =>
  file === demoImage ? demoImageUrlValue : null;

export const rows: Record<string, SessionRow> = {
  demo: {
    id: demoId,
    title: "Refine session status and usage",
    cwd: "D:\\Work\\ClaudeBridge",
    provider: "codex",
    model: "sonnet",
    effort: "medium",
    permission_mode: "default",
    state: "idle",
    branch: "main",
    display_activity: "Just now",
    display_date: "Today, Dec 9",
    cost_usd: 0.084,
  },
  logs: {
    id: "logs",
    title: "Summarize provider fallback logs",
    cwd: "D:\\Work\\LocalRouter",
    provider: "claude",
    model: "sonnet",
    effort: "medium",
    permission_mode: "default",
    state: "streaming",
    display_activity: "7 min ago",
  },
  notes: {
    id: "notes",
    title: "Draft local setup notes",
    cwd: "D:\\Work\\ServiceHub",
    provider: "claude",
    model: "haiku",
    effort: "low",
    permission_mode: "plan",
    state: "idle",
    display_activity: "Yesterday",
  },
  reloaded: {
    id: "reloaded",
    title: "Continue after bridge restart",
    cwd: "D:\\Work\\ClaudeBridge",
    provider: "omniroute",
    model: "sonnet",
    effort: "medium",
    permission_mode: "default",
    state: "stopped",
    display_activity: "Yesterday",
  },
};

export const settings = {
  default_cwd: rows.demo.cwd,
  default_provider: "codex",
  default_model: "sonnet",
  default_effort: "medium",
  default_permission_mode: "default",
};

export const context = {
  used: 79400,
  window: 128000,
  percent: 62,
  branch: "main",
  instructions: ["AGENTS.md"],
  memory_files: ["session-conventions.md", "provider-routing.md"],
  tools: ["PowerShell", "Bash", "Edit", "Write"],
  categories: [
    { name: "Messages", tokens: 32000, percent: 25 },
    { name: "Tool results", tokens: 20500, percent: 16 },
    { name: "System instructions", tokens: 12800, percent: 10 },
    { name: "Memory", tokens: 7700, percent: 6 },
    { name: "Tools and skills", tokens: 6400, percent: 5 },
    { name: "Available", tokens: 48600, percent: 38 },
  ],
};

export const todos = [
  { content: "Trace usage events", status: "completed" },
  { content: "Update footer layout", status: "in_progress" },
  { content: "Check narrow widths", status: "pending" },
];

export const filePath = "mods/provider-picker/hooks/band.ts";
export const permissionInput = { command: "git diff --check -- " + filePath };
export const usage = {
  cost_usd: 0.084,
  last_cost_usd: 0.012,
  duration_s: 266,
  finished_at: Date.now() / 1000,
  provider: "codex",
  model: "gpt-6.1-terra",
  input_tokens: 2100,
  output_tokens: 180,
};

