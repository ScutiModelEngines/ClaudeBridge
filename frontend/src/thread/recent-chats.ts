import type {HistoryRow} from "../api/types"

export const folderKey = (path: string) => path.replace(/\//g, "\\").replace(/\\+$/, "").toLowerCase()

/** The last part of a path; for the whole workspace of a Forge sandbox, the sandbox. */
export const folderName = (path: string) => /^forge:\/\/([^/]+)\/workspace\/?$/.exec(path)?.[1] ?? path.split(/[\\/]/).filter(Boolean).pop() ?? path

export function chatsInFolder(rows: readonly HistoryRow[], cwd: string, open: ReadonlySet<string>, limit = 3): HistoryRow[] {
  const folder = folderKey(cwd)
  return rows.filter((row) => folderKey(row.cwd) === folder && !open.has(row.id))
    .sort((a, b) => b.modified - a.modified).slice(0, limit)
}
