import {reactive} from "vue"
import type {SessionRow} from "../api/types"

// Tab order, tab groups, folder order and folded folders belong to this browser.
export interface Layout {
  tabs: string[]
  folders: string[]
  groups: Map<string, string>
  collapsed: Set<string>
}

const COLLAPSED_KEY = "bridge-ui-collapsed"
export const activeTabKey = (fake: boolean) => fake ? "bridge-demo-active" : "bridge-ui-active"
const layoutKey = (fake: boolean) => fake ? "bridge-demo-layout" : "bridge-ui-layout"

function read(key: string): unknown {
  try { return JSON.parse(localStorage.getItem(key) ?? "null") } catch { return null }
}

function write(key: string, value: unknown) {
  try { localStorage.setItem(key, JSON.stringify(value)) } catch { /* private mode keeps it in memory */ }
}

const cache = new Map<boolean, Layout>()

export function useLayout(fake: boolean): Layout {
  let layout = cache.get(fake)
  if (!layout) {
    const saved = (read(layoutKey(fake)) ?? {}) as {tabs?: string[]; folders?: string[]; groups?: Record<string, string>}
    const collapsed = read(COLLAPSED_KEY)
    layout = reactive({
      tabs: Array.isArray(saved.tabs) ? saved.tabs : [],
      folders: Array.isArray(saved.folders) ? saved.folders : [],
      groups: new Map(Object.entries(saved.groups ?? {})),
      collapsed: new Set<string>(Array.isArray(collapsed) ? collapsed as string[] : []),
    })
    cache.set(fake, layout)
  }
  return layout
}

export function saveLayout(fake: boolean) {
  const {tabs, folders, groups} = useLayout(fake)
  write(layoutKey(fake), {tabs, folders, groups: Object.fromEntries(groups)})
}

export function toggleFolder(fake: boolean, cwd: string) {
  const {collapsed} = useLayout(fake)
  if (!collapsed.delete(cwd)) collapsed.add(cwd)
  write(COLLAPSED_KEY, [...collapsed])
}

export function arranged<T>(items: Iterable<T>, order: readonly string[], key: (item: T) => string): T[] {
  const ranks = new Map(order.map((id, index) => [id, index]))
  return [...items].sort((a, b) => (ranks.get(key(a)) ?? ranks.size) - (ranks.get(key(b)) ?? ranks.size))
}

export const folderName = (cwd: string | undefined) => (cwd ?? "").split(/[\\/]/).filter(Boolean).pop() ?? "No folder"

export function groupByFolder(list: readonly SessionRow[]): Map<string, SessionRow[]> {
  const groups = new Map<string, SessionRow[]>()
  for (const session of list) groups.set(session.cwd ?? "", [...(groups.get(session.cwd ?? "") ?? []), session])
  return groups
}

export function folderKeys(sessions: readonly SessionRow[], layout: Layout): string[] {
  return arranged(groupByFolder(sessions).keys(), layout.folders, (cwd) => cwd)
}

export function moveFolder(fake: boolean, sessions: readonly SessionRow[], source: string, target: string, position: string) {
  const layout = useLayout(fake)
  const order = folderKeys(sessions, layout)
  if (source === target || !order.includes(source) || !order.includes(target)) return
  const remaining = order.filter((cwd) => cwd !== source)
  remaining.splice(remaining.indexOf(target) + Number(position === "after"), 0, source)
  layout.folders = remaining
  saveLayout(fake)
}
