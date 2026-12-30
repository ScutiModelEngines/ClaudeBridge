import {computed, reactive} from "vue"
import {API_BASE} from "../api/http"

export const SEARCH_STEP = 20
const DEBOUNCE_MS = 300

/** One visible line that matched: its role, its plain text and when it was written. */
export interface SearchHit { conversation_id: string; message_id: string; role: string; text: string; at: number }
/** One conversation a search found: why it matched, its dated hits, and whether only part of it was read. */
export interface SearchResult {
  id: string; title: string; cwd: string; provider: string; modified: number;
  match: "title" | "text" | "both"; partial: boolean; hits: SearchHit[]; error: string | null;
}
/** One page of results. `next` is the cursor of the following page, or null at the end. */
export interface SearchPage { total: number; cursor: number | null; next: number | null; results: SearchResult[] }
export interface SearchFields { query: string; folder?: string; provider?: string; cursor?: number }

export interface SearchFilters { folder: string; provider: string }
export const emptyFilters = (): SearchFilters => ({folder: "", provider: ""})

export type SearchFn = (fields: SearchFields, signal?: AbortSignal) => Promise<SearchPage>

/** The literal match ranges of a query in a line of text, so matches can be marked without markup. */
export function matchRanges(text: string, query: string): {start: number; end: number}[] {
  const wanted = query.trim().toLocaleLowerCase()
  if (!wanted) return []
  const haystack = text.toLocaleLowerCase()
  const ranges: {start: number; end: number}[] = []
  let from = 0
  for (;;) {
    const at = haystack.indexOf(wanted, from)
    if (at < 0) break
    ranges.push({start: at, end: at + wanted.length})
    from = at + wanted.length
  }
  return ranges
}

/** One line cut into pieces before, the literal match and after, for every match. */
export function excerptParts(text: string, query: string): {text: string; match: boolean}[] {
  const ranges = matchRanges(text, query)
  if (!ranges.length) return [{text, match: false}]
  const parts: {text: string; match: boolean}[] = []
  let at = 0
  for (const {start, end} of ranges) {
    if (start > at) parts.push({text: text.slice(at, start), match: false})
    parts.push({text: text.slice(start, end), match: true})
    at = end
  }
  if (at < text.length) parts.push({text: text.slice(at), match: false})
  return parts
}

/** A dated excerpt: the line around its first match, with an ellipsis where it was cut. */
export function excerptOf(text: string, query: string, radius = 120): string {
  const wanted = query.trim().toLocaleLowerCase()
  const at = text.toLocaleLowerCase().indexOf(wanted)
  if (at < 0 || text.length <= radius * 2) return text
  const start = Math.max(0, at - radius)
  const end = Math.min(text.length, at + wanted.length + radius)
  return (start ? "…" : "") + text.slice(start, end) + (end < text.length ? "…" : "")
}

/** A short, plain stamp for a hit: the time of day, or the date when it is not today. Empty when unknown. */
export function hitStamp(at: number): string {
  if (!at) return ""
  const date = new Date(at * 1000)
  const clock = date.toLocaleTimeString(undefined, {hour: "numeric", minute: "2-digit"})
  return date.toDateString() === new Date().toDateString()
    ? clock
    : date.toLocaleDateString(undefined, {month: "short", day: "numeric"}) + ", " + clock
}

/** The live search: a protected POST whose query rides in the body, abortable when the query moves on. */
export const liveSearch: SearchFn = async (fields, signal) => {
  const response = await fetch(API_BASE + "history/search", {
    method: "POST",
    headers: {"Content-Type": "application/json", "X-Bridge-UI": "1"},
    body: JSON.stringify(fields),
    signal
  })
  if (!response.ok) {
    const failure = await response.json().catch(() => null)
    throw Object.assign(new Error(failure?.error?.message || `Search failed (${response.status}).`), {status: response.status})
  }
  return await response.json() as SearchPage
}

/** Fake mode: the same shape from fixtures only, with no server call. */
export function createFakeSearch(): SearchFn {
  const folderA = "D:\\Work\\ClaudeBridge"
  const folderB = "D:\\Work\\ServiceHub"
  const now = Math.floor(Date.now() / 1000)
  const fixtures: SearchResult[] = [
    {
      id: "demo", title: "Refine session status and usage", cwd: folderA, provider: "codex", modified: now - 120, match: "both",
      partial: false, error: null, hits: [
        {conversation_id: "demo", message_id: "user-1", role: "user", text: "Show the active provider and last request cost in the session footer.", at: now - 600},
        {conversation_id: "demo", message_id: "assistant-2", role: "assistant", text: "Updated the footer to keep model and effort together. Provider and last cost can wrap to the next row.", at: now - 120}
      ]
    },
    {
      id: "logs", title: "Summarize provider fallback logs", cwd: folderB, provider: "claude", modified: now - 3600, match: "both",
      partial: false, error: null, hits: [
        {conversation_id: "logs", message_id: "logs-user", role: "user", text: "Summarize the provider fallback logs from yesterday.", at: now - 3900}
      ]
    },
    {
      id: "notes", title: "Draft local setup notes", cwd: folderB, provider: "claude", modified: now - 86400, match: "text",
      partial: true, error: null, hits: [
        {conversation_id: "notes", message_id: "notes-reply", role: "assistant", text: "Provider order should stay explicit in the setup notes.", at: now - 86400}
      ]
    }
  ]
  return async (fields) => {
    const wanted = fields.query.trim().toLocaleLowerCase()
    if (!wanted) return {total: 0, cursor: null, next: null, results: []}
    const matched = fixtures
      .filter((row) => (!fields.folder || row.cwd === fields.folder) && (!fields.provider || row.provider === fields.provider))
      .map((row) => ({...row, hits: row.hits.filter((hit) => hit.text.toLocaleLowerCase().includes(wanted))}))
      .filter((row) => row.hits.length || row.title.toLocaleLowerCase().includes(wanted))
      .map((row) => ({...row, match: row.hits.length && row.title.toLocaleLowerCase().includes(wanted) ? "both" as const
        : row.hits.length ? "text" as const : "title" as const}))
    const cursor = fields.cursor ?? 0
    const page = matched.slice(cursor, cursor + SEARCH_STEP)
    const next = cursor + SEARCH_STEP < matched.length ? cursor + SEARCH_STEP : null
    return {total: matched.length, cursor, next, results: page}
  }
}

export interface SearchState {
  open: boolean
  query: string
  filters: SearchFilters
  results: SearchResult[]
  total: number
  next: number | null
  loading: boolean
  paging: boolean
  error: string
  partial: boolean
  touched: boolean
}

export function createSearchState(): SearchState {
  return reactive<SearchState>({
    open: false, query: "", filters: emptyFilters(), results: [], total: 0, next: null,
    loading: false, paging: false, error: "", partial: false, touched: false
  })
}

/** Which conversation a hit opens: its id and the stable id of the turn to reveal. */
export interface OpenTarget { conversationId: string; messageId: string }

export interface SearchStore {
  state: SearchState
  active: import("vue").ComputedRef<boolean>
  setOpen: (open: boolean) => void
  setQuery: (text: string) => void
  setFilter: (name: keyof SearchFilters, value: string) => void
  clearFilters: () => void
  run: () => Promise<void>
  more: () => Promise<void>
  target: (result: SearchResult, hit?: SearchHit) => OpenTarget
}

/** The reactive store for the search dialog: its own query, filters and results, fed by the given search call. */
export function createSearchStore(search: SearchFn): SearchStore {
  const state = createSearchState()
  const active = computed(() => state.open)
  let version = 0
  let debounce: ReturnType<typeof setTimeout> | undefined
  let abort: AbortController | undefined

  async function fetchPage(cursor: number, append: boolean) {
    const mine = ++version
    const text = state.query.trim()
    if (!text) {
      abort?.abort()
      state.results = []
      state.total = 0
      state.next = null
      state.loading = state.paging = false
      state.partial = false
      return
    }
    abort?.abort()
    abort = new AbortController()
    if (append) state.paging = true
    else state.loading = true
    state.error = ""
    try {
      const page = await search({query: text, folder: state.filters.folder, provider: state.filters.provider, cursor}, abort.signal)
      if (mine !== version) return // an older answer: the query has moved on
      state.results = append ? [...state.results, ...page.results] : page.results
      state.total = page.total
      state.next = page.next
      state.partial = page.results.some((result) => result.partial)
    } catch (failure) {
      if (mine !== version || (failure as {name?: string})?.name === "AbortError") return
      state.error = failure instanceof Error ? failure.message : String(failure)
      if (!append) { state.results = []; state.total = 0; state.next = null }
    } finally {
      if (mine === version) state.loading = state.paging = false
    }
  }

  function schedule() {
    clearTimeout(debounce)
    state.touched = true
    debounce = setTimeout(() => void fetchPage(0, false), DEBOUNCE_MS)
  }

  return {
    state,
    active,
    setOpen(open: boolean) {
      state.open = open
      if (!open) {
        clearTimeout(debounce)
        abort?.abort()
        version++
        state.loading = state.paging = false
      }
    },
    setQuery(text: string) {
      state.query = text
      schedule()
    },
    setFilter(name, value) {
      state.filters[name] = value
      schedule()
    },
    clearFilters() {
      state.filters = emptyFilters()
      schedule()
    },
    run: () => fetchPage(0, false),
    more: () => (state.next === null ? Promise.resolve() : fetchPage(state.next, true)),
    target(result, hit) {
      if (hit?.message_id) return {conversationId: result.id, messageId: hit.message_id}
      const first = result.hits.find((each) => each.message_id)
      return {conversationId: result.id, messageId: first?.message_id ?? ""}
    }
  }
}
