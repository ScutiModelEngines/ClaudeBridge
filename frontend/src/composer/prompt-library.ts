import {reactive} from "vue"

export interface PromptTemplate {
  id: string
  name: string
  body: string
  updatedAt: number
}

export type LibraryScope = "device" | "memory"

export interface LibraryStore {
  readonly scope: LibraryScope
  readonly templates: readonly PromptTemplate[]
  readonly error: string
  create(name: string, body: string): PromptTemplate
  update(id: string, name: string, body: string): PromptTemplate
  remove(id: string): void
  retry(): boolean
}

const STORAGE_KEY = "ccb.prompt-library.v1"
const VARIABLE = /\{\{([A-Za-z0-9_]+)\}\}/g
const LOOPBACK = ["localhost", "127.0.0.1", "::1"]
const memory = new Map<string, string>()

function isLoopbackHost(hostname: string): boolean {
  const bare = hostname.replace(/^\[|\]$/g, "")
  return LOOPBACK.includes(bare)
}

/** Storage belongs to this computer only when the page is served from loopback; a shared server keeps templates in memory. */
export function libraryScope(hostname: string = typeof window === "undefined" ? "" : window.location.hostname): LibraryScope {
  return hostname && isLoopbackHost(hostname) ? "device" : "memory"
}

/** The distinct variable names of a body, in the order they first appear. */
export function variablesOf(body: string): string[] {
  const names: string[] = []
  for (const match of body.matchAll(VARIABLE)) {
    if (!names.includes(match[1])) names.push(match[1])
  }
  return names
}

/** One pass over the body: values are inserted literally (a value holding {{x}} is not expanded again), and other braces stay. */
export function fillTemplate(body: string, values: Record<string, string>): string {
  return body.replace(VARIABLE, (whole, name: string) => Object.prototype.hasOwnProperty.call(values, name) ? values[name] : whole)
}

export function normalizeName(name: string): string {
  return name.trim().replace(/\s+/g, " ")
}

/** Why a name and body cannot be saved, or null when they can. `exceptId` is the template being edited. */
export function validateTemplate(templates: readonly PromptTemplate[], name: string, body: string, exceptId?: string): string | null {
  const clean = normalizeName(name)
  if (!clean) return "Give the template a name."
  if (!body.trim()) return "Write the template body."
  const key = clean.toLowerCase()
  if (templates.some((each) => each.id !== exceptId && normalizeName(each.name).toLowerCase() === key)) return `A template named "${clean}" already exists.`
  return null
}

function newId(): string {
  try { return crypto.randomUUID() } catch { return Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 10) }
}

function parse(saved: string | null): PromptTemplate[] {
  if (!saved) return []
  try {
    const raw = JSON.parse(saved) as unknown
    if (!Array.isArray(raw)) return []
    return raw.flatMap((entry) => {
      if (!entry || typeof entry !== "object") return []
      const {id, name, body, updatedAt} = entry as Record<string, unknown>
      if (typeof id !== "string" || typeof name !== "string" || typeof body !== "string") return []
      return [{id, name, body, updatedAt: typeof updatedAt === "number" ? updatedAt : 0}]
    })
  } catch { return [] }
}

function deviceStorage(): Pick<Storage, "getItem" | "setItem"> | null {
  try { return typeof localStorage === "undefined" ? null : localStorage } catch { return null /* blocked by the browser */ }
}

function reasonOf(failure: unknown): string {
  return failure instanceof Error ? failure.message : String(failure)
}

/**
 * Keeps the templates of this browser profile when the page is local, else in this tab's memory.
 * A failed save stays in memory and is reported in `error` until a retry succeeds.
 */
export function createLibraryStore(scope: LibraryScope = libraryScope()): LibraryStore {
  const state = reactive({templates: [] as PromptTemplate[], error: ""})
  try {
    state.templates = parse(scope === "device" ? deviceStorage()?.getItem(STORAGE_KEY) ?? null : memory.get(STORAGE_KEY) ?? null)
  } catch {
    state.error = "Could not read this browser's prompt library."
  }

  function save() {
    try {
      const value = JSON.stringify(state.templates)
      if (scope === "memory") memory.set(STORAGE_KEY, value)
      else {
        const device = deviceStorage()
        if (!device) throw new Error("Browser storage unavailable")
        device.setItem(STORAGE_KEY, value)
      }
      state.error = ""
    } catch (failure) {
      state.error = `Could not save to this browser: ${reasonOf(failure)}. The change is kept for now; try again.`
    }
  }
  function put(template: PromptTemplate) {
    const index = state.templates.findIndex((each) => each.id === template.id)
    state.templates = index < 0 ? [...state.templates, template]
      : state.templates.map((each, at) => at === index ? template : each)
    save()
    return template
  }
  function checked(name: string, body: string, exceptId?: string) {
    const problem = validateTemplate(state.templates, name, body, exceptId)
    if (problem) throw new Error(problem)
    return normalizeName(name)
  }

  return {
    scope,
    get templates() { return state.templates },
    get error() { return state.error },
    create(name, body) {
      return put({id: newId(), name: checked(name, body), body, updatedAt: Date.now()})
    },
    update(id, name, body) {
      if (!state.templates.some((each) => each.id === id)) throw new Error("That template no longer exists.")
      return put({id, name: checked(name, body, id), body, updatedAt: Date.now()})
    },
    remove(id) {
      state.templates = state.templates.filter((each) => each.id !== id)
      save()
    },
    retry() {
      if (!state.error) return true
      save()
      return state.error === ""
    },
  }
}

/** What a shared server kept for the signed-in browser goes when they sign out. */
export function clearLibraryMemory() {
  memory.delete(STORAGE_KEY)
}
