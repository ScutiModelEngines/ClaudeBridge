export interface SessionRow {
  id: string;
  title: string;
  cwd: string;
  provider: string;
  model: string;
  effort: string;
  permission_mode: string;
  state: string;
  branch?: string;
  display_activity?: string;
  display_date?: string;
  cost_usd?: number;
  last_activity?: number;
  background_tasks?: number;
  asking?: boolean;
  created?: number;
  claude_session_id?: string | null;
  auto?: boolean;
  auto_compact?: number;
  project?: ProjectInfo;
  metrics?: SessionMetrics;
  checkpoint?: Checkpoint;
  parent_id?: string;
}

export interface Attachment {
  name: string;
  type?: string;
  data?: string;
  text?: string;
}

export type SessionFields = Partial<Pick<SessionRow, "cwd" | "provider" | "model" | "effort" | "permission_mode" | "auto">> & {resume?: string; fork?: boolean; parent_id?: string};
export type SessionPatch = Partial<Pick<SessionRow, "cwd" | "title" | "provider" | "model" | "effort" | "permission_mode" | "auto" | "auto_compact">>;
export interface ProjectInfo { root?: string; git_root?: string | null; instructions?: string[]; markers?: string[] }
export type SessionMetrics = Record<string, number>;
export interface Checkpoint { outcome?: string; at?: number; turn_started_at?: number; last_activity_at?: number; claude_session_id?: string | null; confirmed_edits?: string[]; last_error_class?: string; task_counts?: Record<string, number>; [key: string]: unknown }
export interface MessageBlock { type: string; text?: string; thinking?: string; id?: string; name?: string; input?: unknown; content?: unknown; tool_use_id?: string; is_error?: boolean; media_type?: string; data?: string }
export interface Todo { content: string; status: string }
export interface WaitingItem { id: string; text: string; mode: string; attachments?: Attachment[] }
export interface ContextCategory { name: string; tokens: number; percent: number }

export interface PermissionSuggestion { type: string; [key: string]: unknown }

export interface Event extends Partial<SessionRow> {
  type: string;
  session_id?: string;
  seq?: number;
  message_id?: string;
  role?: string;
  blocks?: MessageBlock[];
  block?: number;
  text?: string;
  state?: string;
  tool_use_id?: string | null;
  name?: string;
  input?: unknown;
  content?: unknown;
  is_error?: boolean;
  request_id?: string;
  description?: string | null;
  suggestions?: PermissionSuggestion[];
  behavior?: string;
  started_at?: number | null;
  finished_at?: number | null;
  display_time?: string;
  source?: string;
  tokens_per_s?: number | null;
  estimated?: boolean;
  count?: number;
  apply_suggestion?: boolean;
  cached_tokens?: number;
  breakdown?: {source: string; models: Record<string, unknown>[]; usd: number | null; failed: boolean};
  speeds?: {model: string; tokens_per_s: number | null; estimated?: boolean; input_tokens?: number; output_tokens?: number}[];
  worked?: {source: string; model: string; tokens_per_s: number | null; samples: number; input_tokens?: number; output_tokens?: number}[];
  last_cost_usd?: number | null;
  duration_s?: number;
  input_tokens?: number;
  output_tokens?: number;
  tokens?: number;
  tokens_output?: number;
  used?: number;
  window?: number;
  percent?: number;
  categories?: ContextCategory[];
  instructions?: string[];
  memory_files?: string[];
  tools?: string[];
  compacted_at?: number | null;
  items?: Todo[] | WaitingItem[];
  file?: string;
  level?: string;
  code?: string;
  resets_at?: string | number | null;
  [key: string]: unknown;
}
export interface Quota {
  windows: {used_percent: number; window_minutes: number; resets_at: number | null}[];
}

export interface ProviderRow {
  id: string;
  label?: string;
  usable?: boolean;
  models?: string[];
  model_labels?: Record<string, string>;
  model_groups?: Record<string, number>;
  default_model?: string;
  unavailable_models?: string[];
}

export interface Skill { name: string; description: string }
export interface Settings {
  server?: boolean; // the server version, which has a password
  default_cwd: string;
  recent_folders?: string[]; // newest first
  default_provider: string;
  default_model: string;
  default_effort: string;
  default_permission_mode: string;
  auto_provider?: string; // what picks the tier while Auto is on; empty: the chat's own Light tier
  auto_model?: string;
}
export interface HistoryRow { id: string; cwd: string; title: string; modified: number; provider: string; model: string }
export interface McpDescriptor { name: string; characters: number; estimated_tokens: number; large: boolean }
export type McpStrategy = "priority" | "round-robin";
export interface McpAccountFields { name: string; secrets: Record<string, string> }
export interface McpFields { kind: "command" | "http" | "sse"; command?: string; args?: string[]; url?: string; secrets?: Record<string, string>; accounts?: McpAccountFields[]; strategy?: McpStrategy }
export interface McpAccount { name: string; secrets: string[] }
export interface McpServer { id: string; group: "built-in" | "preset" | "own"; kind?: McpFields["kind"]; command?: string; args?: string[]; url?: string; secrets?: string[]; accounts?: McpAccount[]; strategy?: McpStrategy; next_account?: string; name: string; description: string; enabled: boolean; ready: boolean; problem: string | null; timeout_ms?: number; descriptors?: McpDescriptor[]; descriptor_tokens?: number | null }
/** A check result: a state, when it was checked, and a fixed reason code (never a raw response). */
export type McpHealthState = "healthy" | "failed" | "unverified";
export interface McpHealth { id: string; state: McpHealthState; checked_at: number; reason: string | null }
export interface MarketServer { repo: string; name: string; url: string; description: string; category: string; flags: string[] }
export interface MarketPage { categories: string[]; servers: MarketServer[]; total: number; fetched_at: string }
export interface ApiEntry { name: string; url: string; description: string; auth: string; https: string; cors: string; category: string }
export interface ApiMarketPage { categories: string[]; auths: string[]; apis: ApiEntry[]; total: number; fetched_at: string }
export interface McpPrefill { name: string; repo: string; repo_url: string; fields: McpFields | null }
export interface McpConnect { added: boolean; servers: McpServer[] | null; prefill: McpPrefill | null }
export type TierModels = Partial<Record<"haiku" | "sonnet" | "opus" | "fable", string | null>>;
export interface Connection extends TierModels {
  id: string; name: string; kind: string; ready: boolean; tiers: boolean;
  signing_in?: boolean; has_key?: boolean; url?: string; window?: number | null; model?: string | null;
  models?: string[]; old?: string[]; recommended?: TierModels;
}
export type ConnectionFields = TierModels & {key?: string; url?: string; window?: number | null; model?: string};
export interface ModelUpdates { checked: boolean; models: string[]; old: string[]; recommended: TierModels; updates: TierModels }
/** One approved fallback: a provider and a model id. Never FreeRouter, which routes itself. */
export interface FailoverDestination { provider: string; model: string }
export interface FailoverProvider { id: string; label: string }
/** The saved failover list. `off` is the default: no request ever switches until the user turns it on. */
export interface FailoverSettings { enabled: boolean; destinations: FailoverDestination[]; providers: FailoverProvider[] }
export type FailoverClass = "transient" | "quota" | "auth" | "policy" | "validation" | "cancelled" | "unknown";
export interface FailoverVerdict { class: FailoverClass; eligible: boolean }
export interface WorkflowTaskFields { title: string; prompt: string; model: string; provider?: string | null; effort?: string | null; files: string[]; depends_on?: string[] }
export interface WorkflowResult { confirmed_edits: string[]; outside_ownership: string[]; scope: string; outcome: string }
export interface WorkflowTask extends WorkflowTaskFields { depends_on: string[]; id: string; status: string; session_id: string | null; cwd: string; result?: WorkflowResult; review?: string; workspace_changes?: {available: boolean; files?: string[]; scope?: string; reason?: string} }
export type WorkflowChange = ({action: "add"} & WorkflowTaskFields) | {action: "import"; plan: WorkflowTaskFields[]} | {action: "start" | "stop" | "complete" | "reset"; task_id: string; review?: string};
export interface ModelUsage { messages: number; input_tokens: number; output_tokens: number; cache_read_input_tokens: number }
export interface Insights { scope: string; sessions: {origin: string; models: Record<string, ModelUsage>; tool_calls: number; tool_errors: Record<string, number>}[] }
export interface Diagnostics { claude_cli: boolean; python: boolean; session_guard: boolean; transcript_directory: boolean; mcp_catalog: boolean; router_model_capabilities: string; network_probes: string }

/** Feature 16: the local handoff draft, built from the session row and its checkpoint. */
export interface HandoffDraft {
  session_id: string;
  title: string;
  cwd: string;
  provider: string;
  model: string;
  effort: string;
  permission_mode: string;
  outcome: string;
  revision?: number | null;
  sections: Record<HandoffSection, string>;
  default_sections: HandoffSection[];
}
export type HandoffSection = "goal" | "decisions" | "completed" | "changed_paths" | "failed_checks" | "next_action";
export interface HandoffRequest {
  operation_id: string;
  text: string;
  sections: HandoffSection[];
  provider: string;
  model: string;
  effort: string;
  cwd: string;
  title?: string;
  permission_mode?: string;
  revision?: number | null;
}
export interface HandoffResult {
  session_id: string;
  duplicate: boolean;
  provider?: string;
  model?: string;
  cwd?: string;
  title?: string;
}

/** Feature 19: the reconciled recovery state of a session checkpoint. */
export interface RecoveryState {
  session_id: string;
  title: string;
  cwd: string;
  state: string;
  connection: "open" | "closed";
  outcome: string;
  revision?: number | null;
  interrupted: boolean;
  recoverable: boolean;
  needs_inspection: boolean;
  confirmed_edits: string[];
  uncertain_tools: {name?: string; started_at?: number}[];
  outstanding: Record<string, number>;
  last_tool: {name?: string; outcome?: string; duration_s?: number} | null;
}
export type RecoveryAction = "inspect" | "dismiss" | "handoff" | "continue";
export interface RecoveryRequest {
  operation_id: string;
  action: RecoveryAction;
  text: string;
  provider?: string;
  model?: string;
  effort?: string;
  cwd?: string;
  title?: string;
  revision?: number | null;
}
export interface RecoveryResult { action: RecoveryAction; session_id: string; launched: HandoffResult | null }

/** Feature 15: the files a session's successful edits touched, read from recorded evidence only. */
export interface ChangeHunk { turn: string; tool_use_id: string; added: number | null; removed: number | null; recorded: boolean }
export type ChangeCoverage = "full" | "partial" | "unknown";
export type ChangeGap = "no_recorded_edit" | "edited_more_than_once";
export interface ChangeFile {
  path: string;
  added: number;
  removed: number;
  turns: string[];
  hunks: ChangeHunk[];
  gaps: ChangeGap[];
  coverage: ChangeCoverage;
  /** Byte size when the file was read inside the workspace; null on a remote workspace or a missing file. */
  size: number | null;
  /** A change the recording cannot attribute: a missing file whose content moved on. */
  external: boolean | null;
  reason: "remote" | "outside_workspace" | "missing" | "large" | null;
}
export interface SessionChanges {
  session_id: string;
  cwd: string;
  scope: "local" | "remote";
  outcome: string;
  counts: {files: number; added: number; removed: number};
  files: ChangeFile[];
}

/** The folders inside `path`, from the server version. */
export interface FolderListing {
  path: string;
  parent: string | null;
  folders: { name: string; path: string }[];
}

/** What a project profile's stored values may not be used for right now, so the form can say why. */
export interface ProfileAvailability {
  models: string[];
  model_ok: boolean;
  model_problem: string | null;
  mcp_stale: string[];
  mcp_disabled: string[];
  unavailable: boolean;
}
/** The saved launch settings of one project, matched by its execution host and canonical folder.
 *  `saved` is false for a project without a profile (its values are then null). */
export interface ProjectProfile {
  host: string;
  folder: string;
  saved: boolean;
  providers: string[];
  fixed_names: string[];
  enabled_names: string[];
  provider: string | null;
  model: string | null;
  effort: string | null;
  auto: boolean | null;
  mcps: string[] | null;
  auto_compact: number | null;
  availability: ProfileAvailability | null;
}
export type ProjectProfileFields = Pick<ProjectProfile, "host" | "folder" | "provider" | "model" | "effort" | "auto" | "mcps" | "auto_compact">;

/** With `alias`, the user's own SSH config says the server, port, user and key. */
export interface SshFields { name: string; host: string; port: number; user: string; folder: string; alias: string }
/** `detected`: it comes only from the user's SSH config. */
export interface SshConnection extends SshFields { forge: boolean; detected: boolean }
/** `hosts` are the names in the user's SSH config, `key` the public SSH key to add on a server. */
export interface SshConnections { connections: SshConnection[]; hosts: string[]; key: string }

export interface Transport {
  listSessions: () => Promise<SessionRow[]>;
  createSession: (fields: SessionFields) => Promise<SessionRow>;
  sendMessage: (id: string, text: string, attachments?: Attachment[], queue?: boolean) => Promise<void>;
  unqueue: (id: string, item: string) => Promise<void>;
  steer: (id: string, item: string) => Promise<void>;
  rewindMessage: (id: string, messageId: string) => Promise<{ text: string }>;
  editMessage: (id: string, messageId: string, text: string, attachments?: Attachment[]) => Promise<void>;
  stop: (id: string) => Promise<void>;
  answerPermission: (id: string, requestId: string, behavior: string, applySuggestion?: boolean) => Promise<void>;
  patchSession: (id: string, fields: SessionPatch) => Promise<SessionRow>;
  deleteSession: (id: string) => Promise<void>;
  listProviders: () => Promise<ProviderRow[]>;
  listSkills: (cwd?: string) => Promise<Skill[]>;
  getSettings: () => Promise<Settings>;
  listHistory: () => Promise<HistoryRow[]>;
  deleteHistory: (id: string) => Promise<void>;
  stopBridge: () => Promise<{ start: string | null }>;
  restartBridge: () => Promise<void>;
  updateStatus: () => Promise<{ available: boolean; message: string }>;
  applyUpdate: () => Promise<void>;
  updateLog: () => Promise<{ log: string }>;
  testRoute: (provider: string, model?: string) => Promise<{ ok: boolean; message: string }>;
  rememberFolder: (cwd: string) => Promise<{ folders: string[] }>;
  pickFolder: (start: string, name?: string) => Promise<{ path: string | null; listing?: FolderListing }>;
  readProjectProfile: (cwd: string) => Promise<ProjectProfile>;
  saveProjectProfile: (fields: ProjectProfileFields) => Promise<ProjectProfile>;
  resetProjectProfile: (fields: {host: string; folder: string}) => Promise<ProjectProfile>;
  listSandboxes: () => Promise<SshConnections>;
  addSandbox: (fields: SshFields) => Promise<SshConnections>;
  changeSandbox: (name: string, fields: Omit<SshFields, "name">) => Promise<SshConnections>;
  removeSandbox: (name: string) => Promise<SshConnections>;
  forgetSandbox: (name: string) => Promise<void>;
  checkSandbox: (name: string) => Promise<{ claude: string | null; npm: boolean }>;
  setUpSandbox: (name: string) => Promise<{ claude: string }>;
  putSettings: (fields: Partial<Settings>) => Promise<Settings>;
  signOut: () => Promise<void>;
  changePassword: (current: string, password: string) => Promise<void>;
  listMcp: () => Promise<{servers: McpServer[]}>;
  setMcp: (id: string, enabled: boolean) => Promise<{servers: McpServer[]}>;
  addMcp: (name: string, fields: McpFields) => Promise<{servers: McpServer[]}>;
  changeMcp: (id: string, fields: McpFields) => Promise<{servers: McpServer[]}>;
  removeMcp: (id: string) => Promise<{servers: McpServer[]}>;
  checkMcpHealth: (id: string) => Promise<McpHealth>;
  browseMcp: (q: string, category: string) => Promise<MarketPage>;
  refreshMcp: () => Promise<MarketPage>;
  connectMcp: (repo: string) => Promise<McpConnect>;
  browseApis: (q: string, category: string, auth: string) => Promise<ApiMarketPage>;
  refreshApis: () => Promise<ApiMarketPage>;
  listConnections: () => Promise<{providers: Connection[]}>;
  saveConnection: (id: string, fields: ConnectionFields) => Promise<Connection>;
  deleteConnection: (id: string) => Promise<void>;
  listModels: (id: string) => Promise<{models: string[]}>;
  modelUpdates: (id: string, refresh?: boolean) => Promise<ModelUpdates>;
  codexLogin: () => Promise<{ signing_in: boolean }>;
  claudeLogin: () => Promise<{ opened: boolean }>;
  getQuota: () => Promise<Quota>;
  getWorkflow: (id: string) => Promise<WorkflowTask[]>;
  changeWorkflow: (id: string, fields: WorkflowChange) => Promise<WorkflowTask[]>;
  getInsights: () => Promise<Insights>;
  getDiagnostics: () => Promise<Diagnostics>;
  getHandoff: (id: string) => Promise<HandoffDraft>;
  launchHandoff: (id: string, fields: HandoffRequest) => Promise<HandoffResult>;
  getRecovery: (id: string) => Promise<RecoveryState>;
  actOnRecovery: (id: string, fields: RecoveryRequest) => Promise<RecoveryResult>;
  getFailover: () => Promise<FailoverSettings>;
  saveFailover: (fields: {enabled: boolean; destinations: FailoverDestination[]}) => Promise<FailoverSettings>;
  classifyFailover: (status: number | null, code: string | null) => Promise<FailoverVerdict>;
  getChanges: (id: string, turn?: string) => Promise<SessionChanges>;
  openEvents: (id: string, lastSeq: number | null | undefined, onEvent: (event: Event) => void, onState?: (state: string) => void) => () => void;
}

export interface DemoChat {
  ready: Promise<void>;
  showPreview: (preview: string) => void;
}

