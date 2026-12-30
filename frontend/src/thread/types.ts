import type { InjectionKey } from "vue";
import type { Attachment, MessageBlock } from "../api/types";
import type { SessionMessage, SessionState, ToolRecord } from "../store/types";

export interface Draft { text: string; files: Attachment[] }

/** The message box, as far as "Retry from here" needs it (wired by the parent). */
export interface ComposerPort {
  read: (sessionId: string) => Draft;
  fill: (sessionId: string, draft: Draft) => void;
  focus: () => void;
}

export interface CardNode {
  kind: "card"; key: string; info?: ToolRecord; block: MessageBlock; repeat: number;
  calls?: {kind: "call"; key: string; id: string; status: "Complete" | "Failed" | "Running" | "Unknown"}[];
}
export interface ActivityNode { kind: "activity"; key: string; cards: CardNode[] }
export interface ThinkingNode { kind: "thinking"; key: string; text: string }
export interface TextNode { kind: "text"; key: string; text: string }
export type PartNode = ThinkingNode | ActivityNode | TextNode;

export interface MessageNode {
  kind: "message";
  key: string;
  message: SessionMessage;
  user: boolean;
  tools: boolean;
  named: boolean;
  caret: boolean;
  editing: boolean;
  closing: boolean;
  parts: PartNode[];
  /** Messages the copy, fork and read buttons cover; absent when the message has no buttons. */
  turn?: SessionMessage[];
}

export interface FoldNode { kind: "fold"; key: string; label: string; process: boolean; running: boolean; children: HistoryItem[] }
export interface MediaNode { kind: "media"; key: string; file: string }
export interface DateNode { kind: "date"; key: string; text: string }
export type HistoryItem = DateNode | MessageNode | FoldNode | MediaNode | CardNode | ActivityNode | ThinkingNode;

export interface ThreadContext {
  readonly sessionId: string | null;
  readonly session: SessionState | undefined;
  readonly rework: boolean;
  readonly composer: ComposerPort | undefined;
  /** Room for the work column beside the answer. */
  readonly wide: boolean;
  /** What the user opened or closed, and the message being edited; cleared on a session change. */
  ui: {
    cards: Set<string>;
    thinking: Set<string>;
    folds: Map<string, boolean>;
    editing: {messageId: string; text: string} | null;
  };
  run: (kind: "retry" | "edit", operation: () => Promise<unknown>) => Promise<boolean>;
}

export const ThreadKey: InjectionKey<ThreadContext> = Symbol("ThreadKey");
