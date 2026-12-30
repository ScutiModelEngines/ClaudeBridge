import type { ChangeFile, ChangeHunk, SessionChanges } from "../api/types";
import { diffFor, type FileDiff } from "../lib/diff";
import type { SessionState, ToolRecord } from "../store/types";

export interface RecordedDiff {
  toolId: string;
  diff: FileDiff;
}

export interface ChangeRow extends ChangeFile {
  /** The unified diff recorded for each successful edit whose input we still hold, joined to its hunk's turn. */
  diffs: { turn: string; toolId: string; diff: FileDiff }[];
  /** A summary shown in place of a diff when no recorded evidence covers a file. */
  fallback: string | null;
}

export interface ChangesView {
  sessionId: string;
  cwd: string;
  scope: "local" | "remote";
  outcome: string;
  files: ChangeRow[];
  counts: { files: number; added: number; removed: number };
}

function normalize(path: string): string {
  return path.replace(/\\/g, "/");
}

export function relativeTo(cwd: string, path: string): string | null {
  const file = normalize(path);
  const root = normalize(cwd).replace(/\/+$/, "") + "/";
  return file.toLowerCase().startsWith(root.toLowerCase()) ? file.slice(root.length) : null;
}

function isEdit(name: string | undefined): boolean {
  return name === "Edit" || name === "Write" || name === "NotebookEdit";
}

/** The unified diffs the chat still holds for successful edit calls whose input carries before/after text. */
export function recordedDiffs(session: SessionState | undefined): Map<string, FileDiff> {
  const out = new Map<string, FileDiff>();
  if (!session?.tools) return out;
  const cwd = session.meta.cwd ?? "";
  for (const [fallbackId, record] of session.tools as Map<string, ToolRecord>) {
    if (!isEdit(record.name) || record.is_error || !record.complete) continue;
    const input = record.input as { file_path?: unknown } | undefined;
    if (typeof input?.file_path !== "string") continue;
    const path = relativeTo(cwd, input.file_path) ?? normalize(input.file_path);
    const diff = diffFor(record.name as string, input);
    if (diff) out.set(String(record.tool_use_id ?? fallbackId), { ...diff, path });
  }
  return out;
}

function fallbackFor(file: ChangeFile): string | null {
  if (file.reason === "large") return "This file is too large to diff here. Showing line counts only.";
  if (file.reason === "remote") return "Remote workspace: no local diff is read. Showing recorded line counts only.";
  if (file.reason === "outside_workspace") return "This path is outside the workspace folder, so its diff is not shown.";
  if (file.reason === "missing") return "The file is no longer in the workspace, so only the recorded counts are shown.";
  if (file.coverage === "unknown") return "Only a confirmed path was recorded; no before/after text was kept for this edit.";
  if (file.coverage === "partial") return "Some edits were confirmed without recorded before/after text, so the counts are partial.";
  return null;
}

function attachDiffs(file: ChangeFile, diffs: Map<string, FileDiff>): ChangeRow {
  const matched = file.hunks
    .filter((hunk) => hunk.recorded && diffs.has(hunk.tool_use_id))
    .map((hunk) => ({ turn: hunk.turn, toolId: hunk.tool_use_id, diff: diffs.get(hunk.tool_use_id)! }));
  return { ...file, diffs: matched, fallback: matched.length ? null : fallbackFor(file) };
}

export function buildChanges(report: SessionChanges | null, session: SessionState | undefined): ChangesView {
  const diffs = recordedDiffs(session);
  const files = (report?.files ?? []).map((file) => attachDiffs(file, diffs));
  return {
    sessionId: report?.session_id ?? "",
    cwd: report?.cwd ?? session?.meta.cwd ?? "",
    scope: report?.scope ?? "local",
    outcome: report?.outcome ?? "unknown",
    files,
    counts: report?.counts ?? { files: files.length, added: 0, removed: 0 },
  };
}

/** Files the recording cannot attribute: the workspace moved on since the edit, or the path left the root. */
export function unattributed(view: ChangesView): ChangeRow[] {
  return view.files.filter((file) => file.external === true || file.reason === "outside_workspace" || file.reason === "missing");
}

export function attributed(view: ChangesView): ChangeRow[] {
  const hidden = new Set(unattributed(view));
  return view.files.filter((file) => !hidden.has(file));
}

/** One turn's rows, keeping only the hunks and diffs that turn recorded. */
export function forTurn(view: ChangesView, turn: string | null): ChangesView {
  if (!turn) return view;
  const files = view.files
    .filter((file) => file.turns.includes(turn))
    .map((file) => {
      const hunks = file.hunks.filter((hunk) => hunk.turn === turn);
      const diffs = file.diffs.filter((entry) => entry.turn === turn);
      const added = hunks.reduce((sum, hunk) => sum + (hunk.added ?? 0), 0);
      const removed = hunks.reduce((sum, hunk) => sum + (hunk.removed ?? 0), 0);
      return { ...file, hunks, added, removed, diffs, turns: [turn],
        fallback: diffs.length ? null : fallbackFor({ ...file, coverage: hunks.some((h) => h.recorded) ? file.coverage : "unknown" }) };
    });
  return { ...view, files,
    counts: { files: files.length, added: files.reduce((sum, f) => sum + f.added, 0),
      removed: files.reduce((sum, f) => sum + f.removed, 0) } };
}

/** The turns that touched a path, in the order the server recorded them. */
export function turnsIn(view: ChangesView): string[] {
  const seen: string[] = [];
  for (const file of view.files) for (const turn of file.turns) if (!seen.includes(turn)) seen.push(turn);
  return seen;
}

/** Every recorded diff of a path as one copyable text, with its file header. */
export function diffText(row: ChangeRow): string {
  if (!row.diffs.length) return row.fallback ?? "";
  return row.diffs.map(({ diff }) => {
    const lines = diff.rows.map(([, , line]) => line);
    return `--- ${diff.path}\n+++ ${diff.path}\n${lines.join("\n")}`;
  }).join("\n\n");
}

/** A readable label for a turn id: a user message id is not shown raw. */
export function turnLabel(turn: string): string {
  const numbered = /^(?:past-)?user-(.+)$/.exec(turn);
  if (numbered) return "Turn " + numbered[1];
  return turn === "unknown" ? "Unlabeled turn" : turn;
}

export type { ChangeHunk };
