import {ref} from "vue"

/** A model is named by provider and model id, joined with a colon. The same model id on
    two providers is two different entries. */
export type ModelId = string

export const AUTO = "auto"
export const RECENT_LIMIT = 5
const PREFIX = "ccb.models."
const LOOPBACK = new Set(["localhost", "127.0.0.1", "::1"])
const bare = (hostname: string | undefined) => (hostname ?? "").replace(/^\[|\]$/g, "")

/** LocalStorage only when the page is served from this computer; a shared server keeps
    preferences in memory for this session (it cannot tell users apart). */
export function preferencesScope(here: Pick<Location, "hostname"> | undefined = typeof location === "undefined" ? undefined : location): "device" | "memory" {
  return here && LOOPBACK.has(bare(here.hostname)) ? "device" : "memory"
}

export interface ModelPreferenceGroups<Item extends {value: string}> { favorites: Item[]; recents: Item[]; remaining: Item[] }
export interface ModelPreferences { favorites: ModelId[]; recents: ModelId[]; saveFailed: boolean }

export const modelId = (provider: string, model: string): ModelId => `${provider}:${model}`

function normalize(value: unknown): ModelId[] {
  return Array.isArray(value) ? [...new Set(value.filter((id): id is string => typeof id === "string" && id !== ""))] : []
}

const memory = new Map<string, string>()
const keyOf = (scope: string, name: "favorites" | "recents") => `${PREFIX}${name}.v1.${scope}`

function read(name: "favorites" | "recents", scope: string): ModelId[] {
  try {
    const raw = scope === "device" ? localStorage.getItem(keyOf(scope, name)) : memory.get(keyOf(scope, name)) ?? null
    return normalize(raw ? JSON.parse(raw) : null).slice(0, name === "recents" ? RECENT_LIMIT : undefined)
  } catch { return [] }
}

function write(name: "favorites" | "recents", scope: string, ids: ModelId[]): boolean {
  if (scope !== "device") { memory.set(keyOf(scope, name), JSON.stringify(ids)); return true }
  try { localStorage.setItem(keyOf(scope, name), JSON.stringify(ids)); return true } catch { return false }
}

/** Reactive favorites and recents, shared by every model picker. */
export const modelPreferences = ref<ModelPreferences>({favorites: read("favorites", preferencesScope()), recents: read("recents", preferencesScope()), saveFailed: false})

/** The scope of this page: "device" on localhost, "memory" on a shared server. */
export const modelPreferenceScope = preferencesScope()

/** Reload from storage, e.g. when a picker opens or after another tab changed them. */
export function reloadModelPreferences(scope: string = modelPreferenceScope): void {
  modelPreferences.value = {...modelPreferences.value, favorites: read("favorites", scope), recents: read("recents", scope)}
}

function store(favorites: ModelId[], recents: ModelId[], scope: string): boolean {
  const ok = write("favorites", scope, favorites) && write("recents", scope, recents)
  modelPreferences.value = {favorites, recents, saveFailed: !ok}
  return ok
}

/** Star or unstar an available model without selecting it. */
export function toggleFavorite(id: ModelId, scope: string = modelPreferenceScope): boolean {
  const {favorites, recents} = modelPreferences.value
  const next = favorites.includes(id) ? favorites.filter((each) => each !== id) : [...favorites, id]
  return store(next, recents, scope)
}

/** A successful manual selection: newest first, distinct, capped at five. Auto never calls this. */
export function rememberSelection(id: ModelId, scope: string = modelPreferenceScope): boolean {
  if (id === AUTO) return true
  const {favorites, recents} = modelPreferences.value
  return store(favorites, [id, ...recents.filter((each) => each !== id)].slice(0, RECENT_LIMIT), scope)
}

/** Retry the last failed save with the values the user already chose. */
export function retryModelPreferences(scope: string = modelPreferenceScope): boolean {
  const {favorites, recents} = modelPreferences.value
  return store(favorites, recents, scope)
}

/** Drop the in-memory choices of a shared-server session at logout; persisted device choices stay. */
export function clearModelPreferences(): void {
  memory.clear()
  reloadModelPreferences("memory")
}

export function isFavorite(id: ModelId): boolean { return modelPreferences.value.favorites.includes(id) }

/** Ordered groups: favorites first, then the five latest distinct manual selections that are not
    already favorites, then the remaining available choices. Unavailable entries are hidden and
    the current selection stays in the list. A favorite that returns comes back in its group. */
export function groupModels<Item extends {value: string; disabled?: boolean}>(options: readonly Item[], provider: string,
  unavailable: Iterable<string> = [], selected?: string): ModelPreferenceGroups<Item> {
  const blocked = new Set(unavailable)
  // The current selection stays visible even when it became unavailable; every other hidden entry drops out.
  const available = options.filter((o) => o.value !== AUTO && (o.disabled !== true || o.value === selected)
    && (!blocked.has(o.value) || o.value === selected))
  const byValue = new Map(available.map((o) => [o.value, o]))
  const prefix = provider + ":"
  const valueOf = (id: ModelId) => id.slice(prefix.length)
  const shown = new Set<string>()
  const favorites: Item[] = []
  const recents: Item[] = []
  const {favorites: savedFavorites, recents: savedRecents} = modelPreferences.value
  for (const id of savedFavorites) {
    if (!id.startsWith(prefix)) continue
    const option = byValue.get(valueOf(id))
    if (option && !shown.has(option.value)) { favorites.push(option); shown.add(option.value) }
  }
  for (const id of savedRecents) {
    if (!id.startsWith(prefix)) continue
    const option = byValue.get(valueOf(id))
    if (option && !shown.has(option.value)) { recents.push(option); shown.add(option.value) }
  }
  return {favorites, recents, remaining: available.filter((o) => !shown.has(o.value))}
}
