import type {HistoryRow, SessionRow} from "../api/types"
import {folderKey} from "../thread/recent-chats"
import {arranged} from "./layout"

export interface ChatFolder {
  cwd: string
  open: SessionRow[]
  saved: HistoryRow[]
}

export const isFork = (row: SessionRow, rows: readonly SessionRow[]) => rows.some(({id}) => id === row.parent_id)

/** Each fork right after its parent; a fork whose parent is closed stands on its own. */
function withForks(rows: readonly SessionRow[]): SessionRow[] {
  const family = (row: SessionRow): SessionRow[] => [row, ...rows.filter(({parent_id}) => parent_id === row.id).flatMap(family)]
  return rows.filter((row) => !isFork(row, rows)).flatMap(family)
}

/** Open and closed chats by folder: the user's folder order first, then folders with open chats, then the newest closed ones. */
export function chatFolders(open: readonly SessionRow[], saved: readonly HistoryRow[], order: readonly string[]): ChatFolder[] {
  const folders = new Map<string, ChatFolder>()
  const folderOf = (cwd: string) => {
    const key = folderKey(cwd)
    let folder = folders.get(key)
    if (!folder) folders.set(key, folder = {cwd, open: [], saved: []})
    return folder
  }
  for (const row of open) folderOf(row.cwd ?? "").open.push(row)
  for (const folder of folders.values()) folder.open = withForks(folder.open)
  const active = new Set(open.map((row) => row.claude_session_id))
  for (const row of [...saved].sort((a, b) => b.modified - a.modified)) if (!active.has(row.id)) folderOf(row.cwd).saved.push(row)
  return arranged(folders.values(), order.map(folderKey), ({cwd}) => folderKey(cwd))
}

export function removalText(open: number, saved: number): {title: string; text: string; label: string} {
  if (!saved) return {title: open === 1 ? "Close chat?" : `Close ${open} chats?`, text: "Their conversations stay saved on this PC.", label: "Close"}
  const moved = saved === 1 ? "It moves to the Recycle Bin." : "They move to the Recycle Bin."
  if (!open) return {title: saved === 1 ? "Delete conversation?" : `Delete ${saved} conversations?`, text: moved, label: "Delete"}
  return {title: `Delete ${saved} and close ${open}?`, label: "Delete and close",
    text: `Closed conversations to delete: ${saved}. ${moved} Open chats to close: ${open}. Their conversations stay saved.`}
}

export function matchingFolders(folders: readonly ChatFolder[], text: string, provider: (id: string) => string): ChatFolder[] {
  const wanted = text.trim().toLowerCase()
  if (!wanted) return [...folders]
  const matches = (row: SessionRow | HistoryRow) => [row.title, row.cwd, provider(row.provider)].some((value) => value?.toLowerCase().includes(wanted))
  return folders.map(({cwd, open, saved}) => ({cwd, open: open.filter(matches), saved: saved.filter(matches)}))
    .filter(({open, saved}) => open.length || saved.length)
}
