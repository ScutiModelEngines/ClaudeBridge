import type { ChangeFile, SessionChanges } from "./types";

/** Demo edits: one file edited across two turns, one that only has a confirmed path, and a large file. */
const files: ChangeFile[] = [
  {
    path: "mods/provider-picker/hooks/band.ts",
    added: 5, removed: 3, turns: ["user-1", "user-2"],
    hunks: [
      { turn: "user-1", tool_use_id: "edit", added: 3, removed: 3, recorded: true },
      { turn: "user-2", tool_use_id: "edit-2", added: 2, removed: 0, recorded: true },
    ],
    gaps: ["edited_more_than_once"], coverage: "full", size: 4210, external: null, reason: null,
  },
  {
    path: "mods/provider-picker/hooks/format-cost.ts",
    added: 4, removed: 0, turns: ["user-2"],
    hunks: [{ turn: "user-2", tool_use_id: "write", added: 4, removed: 0, recorded: true }],
    gaps: [], coverage: "full", size: 120, external: null, reason: null,
  },
  {
    path: "src/ui/routes/workflow_routes.py",
    added: 0, removed: 0, turns: [],
    hunks: [], gaps: ["no_recorded_edit"], coverage: "unknown", size: 18300, external: null, reason: null,
  },
];

export function demoChanges(id: string, turn?: string): SessionChanges {
  const shown = turn ? files.filter((file) => file.turns.includes(turn)) : files;
  return {
    session_id: id, cwd: "D:\\Work\\ClaudeBridge", scope: "local", outcome: "in_progress",
    counts: { files: shown.length, added: shown.reduce((sum, f) => sum + f.added, 0),
      removed: shown.reduce((sum, f) => sum + f.removed, 0) },
    files: shown.map((file) => ({ ...file, turns: [...file.turns], hunks: file.hunks.map((h) => ({ ...h })),
      gaps: [...file.gaps] })),
  };
}
