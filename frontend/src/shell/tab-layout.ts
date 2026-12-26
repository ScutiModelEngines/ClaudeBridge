import type {SessionRow} from "../api/types"
import {arranged, saveLayout, useLayout, type Layout} from "./layout"

// Tabs and tab groups in the order shown, keyed "tab:<id>" or "group:<uuid>".
export function tabItems(sessions: readonly SessionRow[], layout: Layout): Map<string, SessionRow[]> {
  const items = new Map<string, SessionRow[]>()
  // sessions are newest first; tabs not yet placed by hand keep oldest-left, so a new tab lands on the right.
  for (const session of arranged([...sessions].reverse(), layout.tabs, ({id}) => id)) {
    const group = layout.groups.get(session.id)
    const key = group ? "group:" + group : "tab:" + session.id
    const list = items.get(key)
    if (list) list.push(session)
    else items.set(key, [session])
  }
  return items
}

export function pruneGroups(fake: boolean, sessions: readonly SessionRow[]) {
  const {groups} = useLayout(fake)
  let changed = false
  const live = sessions.length ? new Set(sessions.map(({id}) => id)) : null
  const counts = new Map<string, number>()
  for (const [id, group] of [...groups]) {
    if (live && !live.has(id)) {
      groups.delete(id)
      changed = true
    } else counts.set(group, (counts.get(group) ?? 0) + 1)
  }
  for (const [id, group] of [...groups]) {
    if ((counts.get(group) ?? 0) < 2) {
      groups.delete(id)
      changed = true
    }
  }
  if (changed) saveLayout(fake)
}

export function ungroup(fake: boolean, sessions: readonly SessionRow[], id: string) {
  useLayout(fake).groups.delete(id)
  pruneGroups(fake, sessions)
  saveLayout(fake)
}

export function ungroupAll(fake: boolean, group: string) {
  const {groups} = useLayout(fake)
  for (const [id, value] of [...groups]) if (value === group) groups.delete(id)
  saveLayout(fake)
}

export function moveTab(fake: boolean, sessions: readonly SessionRow[], source: string, target: string | null,
  position: string | null, leave = false) {
  const layout = useLayout(fake)
  const items = tabItems(sessions, layout)
  const sourceId = source.slice(4)
  if (!target) {
    if (leave && source.startsWith("tab:")) ungroup(fake, sessions, sourceId)
    return
  }
  const targetId = target.slice(4)
  const moving = source.startsWith("tab:") ? sessions.filter(({id}) => id === sourceId) : items.get(source)
  if (!moving?.length || source === target) return
  const keys = [...items.keys()]
  const sourceKey = keys.find((key) => items.get(key)!.some(({id}) => id === moving[0].id))
  const targetKey = keys.find((key) => key === target || (target.startsWith("tab:") && items.get(key)!.some(({id}) => id === targetId)))
  if (!targetKey || source === targetKey) return
  if (position === "merge" && target.startsWith("tab:")) {
    const group = layout.groups.get(targetId) ?? crypto.getRandomValues(new Uint32Array(4)).join("-")
    layout.groups.set(targetId, group)
    for (const {id} of moving) layout.groups.set(id, group)
  } else if (source.startsWith("tab:") && (leave || targetKey !== sourceKey)) {
    layout.groups.delete(sourceId)
  }
  const moved = new Set(moving.map(({id}) => id))
  const remaining = [...items.values()].flat().map(({id}) => id).filter((id) => !moved.has(id))
  const targetIds = items.get(targetKey)!.map(({id}) => id).filter((id) => !moved.has(id))
  const after = position !== "before"
  const anchor = position === "merge" || (targetKey === sourceKey && source.startsWith("tab:"))
    ? targetId : after ? targetIds[targetIds.length - 1] : targetIds[0]
  const at = remaining.indexOf(anchor ?? "")
  if (at < 0) return
  remaining.splice(at + Number(after), 0, ...moved)
  layout.tabs = remaining
  pruneGroups(fake, sessions)
  saveLayout(fake)
}
