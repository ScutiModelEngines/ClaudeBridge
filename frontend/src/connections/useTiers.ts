import {reactive} from "vue"
import type {Connection, TierModels} from "../api/types"
import {PICKERS, TIER_FIELDS, type TierId} from "./shared"

const DISMISSED = "connections-dismissed-updates"
function readDismissed(): string[] {
  try { return JSON.parse(localStorage.getItem(DISMISSED) ?? "[]") ?? [] } catch { return [] }
}

export interface Catalog { models?: string[]; old?: string[]; recommended?: TierModels }
export interface TierOption { label: string; value: string; group: number }

export function useTiers(provider: Connection) {
  // Codex and Claude pick from the models of their catalog; the other providers take any id.
  const own = provider.kind === "codex" || provider.kind === "claude"
  const state = reactive({
    fields: {haiku: "", sonnet: "", opus: "", fable: ""} as Record<TierId, string>,
    base: "",
    catalog: {} as Catalog,
    newer: {} as TierModels,
    dismissed: readDismissed(),
  })

  function values(): TierModels {
    return Object.fromEntries(TIER_FIELDS
      .map(([id]) => [id, state.fields[id].trim()]).filter(([, value]) => value))
  }
  const snapshot = () => JSON.stringify(values())
  const offerKey = (id: TierId) => `${provider.id}:${id}:${state.newer[id]}`

  function fill(row: TierModels) {
    for (const [id] of TIER_FIELDS) state.fields[id] = row[id] ?? ""
    state.base = snapshot()
  }
  fill(provider)

  return reactive({
    pick: own || PICKERS.includes(provider.id),
    fields: state.fields,
    fill,
    values,
    get dirty() { return snapshot() !== state.base },
    get models() { return [...(state.catalog.models ?? []), ...(state.catalog.old ?? [])] },
    // Current models first, then the old ones apart. The chosen model is always listed.
    options(id: TierId): TierOption[] {
      const current = state.fields[id]
      const older = new Set(own ? [] : state.catalog.old ?? []) // Codex and Claude list current models only
      const now = new Set([...(current && !older.has(current) ? [current] : []), ...(state.catalog.models ?? [])])
      const option = (group: number) => (model: string): TierOption => ({
        value: model, group,
        label: state.catalog.recommended?.[id] === model ? model + " (recommended)" : model,
      })
      return [...[...now].map(option(0)), ...[...older].filter((model) => !now.has(model)).map(option(1))]
    },
    suggest(catalog: Catalog | string[]) {
      state.catalog = Array.isArray(catalog) ? {models: catalog} : catalog
    },
    recommend(updates?: TierModels) { state.newer = updates ?? {} },
    // A newer version of a tier's model is only offered beside the field; the person decides to use it.
    offer(id: TierId): string {
      const model = state.newer[id]
      return model && state.fields[id].trim() !== model && !state.dismissed.includes(offerKey(id)) ? model : ""
    },
    apply(id: TierId) { state.fields[id] = state.newer[id] ?? state.fields[id] },
    skip(id: TierId) {
      state.dismissed = [...readDismissed(), offerKey(id)]
      localStorage.setItem(DISMISSED, JSON.stringify(state.dismissed))
    },
    revert() {
      const saved: TierModels = JSON.parse(state.base)
      for (const [id] of TIER_FIELDS) state.fields[id] = saved[id] ?? ""
    },
  })
}

export type Tiers = ReturnType<typeof useTiers>
