import type {HistoryRow} from "../api/types"

export const folderKey = (path: string) => path.replace(/\//g, "\\").replace(/\\+$/, "").toLowerCase()

export const folderName = (path: string) => path.split(/[\\/]/).filter(Boolean).pop() ?? path

/** Saved chats of one folder, newest first, without those already open in a tab. */
export function chatsInFolder(rows: readonly HistoryRow[], cwd: string, open: ReadonlySet<string>, limit = 3): HistoryRow[] {
  const folder = folderKey(cwd)
  return rows.filter((row) => folderKey(row.cwd) === folder && !open.has(row.id))
    .sort((a, b) => b.modified - a.modified).slice(0, limit)
}
