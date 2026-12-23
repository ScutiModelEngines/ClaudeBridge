import type {HistoryRow, SessionRow} from "../api/types"
import {folderKey} from "../thread/recent-chats"
import {arranged} from "./layout"

export interface ChatFolder {
  cwd: string
  open: SessionRow[]
  saved: HistoryRow[]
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
  const active = new Set(open.map((row) => row.claude_session_id))
  for (const row of [...saved].sort((a, b) => b.modified - a.modified)) if (!active.has(row.id)) folderOf(row.cwd).saved.push(row)
  return arranged(folders.values(), order.map(folderKey), ({cwd}) => folderKey(cwd))
}

/** Keeps the chats whose title, folder or provider holds the text. */
export function matchingFolders(folders: readonly ChatFolder[], text: string, provider: (id: string) => string): ChatFolder[] {
  const wanted = text.trim().toLowerCase()
  if (!wanted) return [...folders]
  const matches = (row: SessionRow | HistoryRow) => [row.title, row.cwd, provider(row.provider)].some((value) => value?.toLowerCase().includes(wanted))
  return folders.map(({cwd, open, saved}) => ({cwd, open: open.filter(matches), saved: saved.filter(matches)}))
    .filter(({open, saved}) => open.length || saved.length)
}
