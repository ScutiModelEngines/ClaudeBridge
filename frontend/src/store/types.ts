import type { InjectionKey } from "vue";
import type { Attachment, ContextCategory, Event, MessageBlock, PermissionSuggestion, ProviderRow, SessionFields, SessionRow, Todo, Transport, WaitingItem } from "../api/types";

export type WorkedEntry = {source: string; model: string; tokens_per_s: number | null; samples: number; min?: number; max?: number; input_tokens?: number; output_tokens?: number};

export interface PermissionRequest {
  request_id?: string;
  name?: string;
  description?: string | null;
  suggestions?: PermissionSuggestion[];
  [key: string]: unknown;
}

export interface SessionMessage {
  message_id?: string;
  role?: string;
  blocks?: MessageBlock[];
  local?: boolean;
  sent_at?: number;
  partial?: boolean;
  done?: Record<string, unknown>;
  [key: string]: unknown;
}

export type ToolRecord = Record<string, unknown> & {started?: number; media?: {file?: string}; name?: string};

export interface PermissionResult { request_id?: string; behavior?: string; name?: string }
export interface Notice { type: string; text?: string; code?: string; level?: string; resets_at?: string | number | null }

export interface SessionState {
  meta: Partial<Pick<SessionRow, "title" | "cwd" | "provider" | "model" | "effort" | "permission_mode" | "claude_session_id" | "auto" | "auto_compact" | "project" | "metrics" | "checkpoint" | "branch">>;
  status: string;
  messages: SessionMessage[];
  waiting: WaitingItem[];
  todos: Todo[];
  backgroundTasks: number;
  historyRevision: number;
  route: {source: string; model: string} | null;
  speed: {model: string; tokens_per_s: number | null; estimated?: boolean} | null;
  usage: {cost_usd: number; last_cost_usd: number | null; duration_s: number; [key: string]: unknown};
  context: {used: number; window: number; percent: number; categories: ContextCategory[]; compacted_at: number | null; [key: string]: unknown};
  notice: Notice | null;
  pendingPermission: PermissionRequest | null;
  permissionQueue: PermissionRequest[];
  permissionPage: number;
  permissionResult?: PermissionResult | null;
  connection?: string;
  loading?: boolean | "arriving";
  startedAt?: number | null;
  starting?: boolean;
  startingAt?: number | null;
  displayDate?: string;
  tools?: Map<string, ToolRecord>;
}

export interface StoreState {
  sessions: SessionRow[];
  providers: ProviderRow[];
  activeId: string | null;
  panelOpen: boolean;
  byId: Record<string, SessionState>;
}

export interface Store {
  state: StoreState;
  subscribe: (fn: (state: StoreState) => void) => () => void;
  dispatch: (event: Event) => void;
  actions: {
    send: (text: string, files?: Attachment[]) => Promise<boolean>;
    add: (text: string, files?: Attachment[], queue?: boolean, id?: string | null) => Promise<void>;
    unqueue: (itemId: string) => ReturnType<Transport["unqueue"]> | undefined;
    steer: (itemId: string) => ReturnType<Transport["steer"]> | undefined;
    retry: (messageId: string) => Promise<Awaited<ReturnType<Transport["rewindMessage"]>> | null>;
    edit: (messageId: string, text: string, files?: Attachment[]) => Promise<boolean>;
    select: (id: string | null) => void;
    stop: () => ReturnType<Transport["stop"]> | undefined;
    answerPermission: (requestId: string, behavior: string, applySuggestion?: boolean) => Promise<void>;
    setPermissionPage: (page: number) => void;
    loadProviders: (options?: {refresh?: boolean}) => Promise<ProviderRow[]>;
    createSession: (fields: SessionFields) => Promise<SessionRow>;
    closeSession: (id: string) => Promise<void>;
    setPanelOpen: (open: boolean) => void;
    setFolder: (folder?: string) => Promise<void>;
    setAutoCompact: (percent: number) => Promise<void>;
  };
}

export const StoreKey: InjectionKey<Store> = Symbol("StoreKey");
export const TransportKey: InjectionKey<Transport> = Symbol("TransportKey");
export const FakeKey: InjectionKey<boolean> = Symbol("FakeKey");
