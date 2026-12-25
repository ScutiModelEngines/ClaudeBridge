import type { ProviderRow } from "../api/types";
export type { ProviderRow } from "../api/types";

export const modeLabels = {
  default: "Ask before changes", acceptEdits: "Accept edits", plan: "Plan mode",
  bypassPermissions: "Bypass permissions"
};
export const effortOptions = ["low", "medium", "high", "xhigh", "max"];
export const titleCase = (text: string): string => text ? text[0].toUpperCase() + text.slice(1) : "";

// Behind FreeRouter now: only turns of older chats still name them.
const RETIRED: Record<string, string> = {freellmapi: "FreeLLMAPI", omniroute: "OmniRoute"};
export function providerLabel(id: string, providers: readonly ProviderRow[]): string {
  return providers.find((provider) => provider.id === id)?.label ?? RETIRED[id] ?? id;
}

// Provider order with a gap between groups; a provider not listed goes last.
const providerGroups = [["freemodels"], ["claude", "codex"], ["anthropic", "openai"], ["deepseek", "minimax", "openrouter"]];
export const providerGroup = (id: string): number => {
  const group = providerGroups.findIndex((ids) => ids.includes(id));
  return group < 0 ? providerGroups.length : group;
};
export const providerRank = (id: string): number => {
  const rank = providerGroups.flat().indexOf(id);
  return rank < 0 ? providerGroups.flat().length : rank;
};

const TIER_MARKS: Record<string, string> = {haiku: "light", sonnet: "standard", opus: "heavy", fable: "extreme"};
// Mark name of a model tier (the i-t-<tier> symbols); a model that is no tier gets the plain plug.
export const tierMark = (model: string): string => {
  const tier = TIER_MARKS[model] ?? String(model).replace(/^freemodels-/, "");
  return document.getElementById("i-t-" + tier) ? "t-" + tier : "plug";
};
export const effortMark = (value: string): string => String(effortOptions.indexOf(value) + 1);

export function rankedProviders(providers: readonly ProviderRow[]): ProviderRow[] {
  return [...providers].sort((a, b) => providerRank(a.id) - providerRank(b.id));
}

// "sonnet" is a tier: each provider maps it to its own model, so the label names both.
export function modelLabel(providers: readonly ProviderRow[], provider: string, model: string): string {
  return providers.find(({id}) => id === provider)?.model_labels?.[model] ?? model;
}

// FreeRouter lists its tiers, then the pinned named models, then the unpinned ones, each with the available first (FreeRouter orders them); the number is the group (a gap goes between groups).
export const modelGroup = (row: ProviderRow | undefined, model: string): number =>
  row?.id === "freemodels" ? row.model_groups?.[model] ?? 0 : model === "default" ? 1 : 0;
export const groupModels = (row: ProviderRow | undefined, models: string[]): string[] => row?.id === "freemodels"
  ? [...models].sort((a, b) => modelGroup(row, a) - modelGroup(row, b)) : models;
