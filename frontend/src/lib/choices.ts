import type {ProviderRow} from "../api/types"
import {groupModels, modelGroup, modelLabel, providerGroup, rankedProviders, tierMark} from "./labels"

export interface Choice {
  label: string
  value: string
  disabled?: boolean
  group?: string | number
  mark?: string
}

// A provider that is not set up or not reachable stays listed but cannot be picked.
export function providerChoices(providers: readonly ProviderRow[], selected: string): Choice[] {
  return rankedProviders(providers).map(({id, label, usable}) => ({
    value: id,
    label: (label ?? id) + (usable === false ? " (Unavailable)" : ""),
    disabled: usable === false && id !== selected,
    group: providerGroup(id),
    mark: "p-" + id,
  }))
}

export function modelChoices(providers: readonly ProviderRow[], provider: string, selected?: string): Choice[] {
  const row = providers.find(({id}) => id === provider)
  const models = groupModels(row, row?.models ?? [])
  // Standard unless told otherwise: the first tier in the list is Light.
  const wanted = selected ?? (models.includes("sonnet") ? "sonnet" : undefined)
  const values = [...new Set(wanted ? [...models, wanted] : models)]
  return values.map((model) => ({
    value: model,
    label: modelLabel(providers, provider, model),
    group: modelGroup(row, model),
    mark: tierMark(model),
  }))
}

export const AUTO = "auto"
const AUTO_TIERS = ["haiku", "sonnet", "opus"]
const FREE_AUTO_TIERS = ["freemodels-light", "freemodels-standard", "freemodels-heavy"]
/** The bridge picks one of these tiers for each request. */
export const autoChoice = (providers: readonly ProviderRow[], provider: string): Choice[] => {
  const models = providers.find(({id}) => id === provider)?.models ?? []
  return (provider === "freemodels" ? FREE_AUTO_TIERS : AUTO_TIERS).every((tier) => models.includes(tier))
    ? [{value: AUTO, label: "Auto · picks a tier for each request", group: AUTO, mark: "t-auto"}] : []
}

export const choose = (options: readonly Choice[], selected?: string): string =>
  options.some((option) => option.value === selected) ? selected as string : options[0]?.value ?? ""

export function availableModels(providers: readonly ProviderRow[], provider: string, selected?: string): {options: Choice[]; value: string} {
  const row = providers.find(({id}) => id === provider)
  const free = row?.id === "freemodels"
  const preferred = free && !(row?.models ?? []).includes(selected ?? "") ? undefined : selected
  const start = row?.default_model ?? (free ? "freemodels-standard" : "sonnet") // the one set in Connections, else Standard
  const unavailable = new Set(row?.unavailable_models ?? [])
  const options = modelChoices(providers, provider, preferred).map((option) => unavailable.has(option.value)
    ? {...option, disabled: true, label: option.label + " (Unavailable)"} : option)
  if (!free) return {options, value: choose(options, preferred ?? (options.some(({value}) => value === start) ? start : undefined))}
  const pick = options.find((option) => option.value === preferred && !option.disabled)
    ?? options.find((option) => option.value === start && !option.disabled)
    ?? options.find((option) => option.value === "freemodels-standard" && !option.disabled)
    ?? options.find((option) => !option.disabled)
  return {options, value: pick?.value ?? ""}
}
