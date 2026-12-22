import type { ProviderRow } from "./types";

interface FreeRow { id: string; label: string; available: boolean; tier?: string | null; pinned?: boolean; group?: number }

const freeTiers: FreeRow[] = [
  { id: "freemodels-light", label: "Light", available: true },
  { id: "freemodels-standard", label: "Standard", available: true },
  { id: "freemodels-heavy", label: "Heavy", available: true },
  { id: "freemodels-extreme", label: "Extreme", available: false },
];
const freeNamed: FreeRow[] = [
  { id: "freemodels-gpt-6-3-astra", label: "GPT-6.3 Astra", tier: "extreme", available: false, pinned: true },
  { id: "freemodels-claude-opus-5-5", label: "Claude Opus 5.5", tier: "heavy", available: true, pinned: true },
  { id: "freemodels-gemini-4-neon", label: "Gemini Neon", tier: "extreme", available: false, pinned: true },
  { id: "freemodels-qwen4", label: "Qwen4", tier: null, available: false, pinned: true },
  { id: "freemodels-nemotron-3-5-super-vl", label: "Nemotron 3 5 Super VL", tier: "heavy", available: true, pinned: false },
  { id: "freemodels-llama-3-3-70b", label: "Llama 3 3 70B", tier: "light", available: false, pinned: false },
];
const TIER_RANK: Record<string, number> = { extreme: 0, heavy: 1, standard: 2, light: 3 };

// Tiers, then pinned, then unpinned named models; available first, then extreme to light.
const freeModelList = (): FreeRow[] => [
  ...freeTiers.map((tier) => ({ id: tier.id, label: tier.label, available: tier.available, tier: tier.id.slice(11), group: 0 })),
  ...freeNamed.map((model) => ({ ...model, group: model.pinned ? 1 : 2 })),
].sort(
  (a, b) =>
    a.group - b.group ||
    Number(!a.available) - Number(!b.available) ||
    (TIER_RANK[a.tier ?? ""] ?? 4) - (TIER_RANK[b.tier ?? ""] ?? 4) ||
    a.label.localeCompare(b.label)
);

const tierModels = ["haiku", "sonnet", "opus", "fable"];
const comboLabels = { haiku: "Light · combo/light", sonnet: "Standard · combo/standard", opus: "Heavy · combo/heavy", fable: "Extreme · combo/extreme" };

export const freeModels = {
  async listProviders(): Promise<ProviderRow[]> {
    const list = freeModelList();
    return [
      {
        id: "freemodels",
        label: "FreeRouter",
        models: list.filter((model) => (model.group ?? 0) < 2).map((model) => model.id),
        model_labels: Object.fromEntries(list.map((model) => [model.id, model.label])),
        model_groups: Object.fromEntries(list.map((model) => [model.id, model.group ?? 0])),
        unavailable_models: list.filter((model) => !model.available).map((model) => model.id),
      },
      {
        id: "codex",
        label: "Codex",
        usable: true,
        models: tierModels,
        model_labels: { haiku: "Light · gpt-5.6-terra", sonnet: "Standard · gpt-6.1-sol", opus: "Heavy · gpt-6.2-sol", fable: "Extreme · gpt-6.2-sol" },
      },
      {
        id: "claude",
        label: "Claude",
        models: tierModels,
        model_labels: { haiku: "Light · claude-haiku-5-5", sonnet: "Standard · claude-sonnet-5-5", opus: "Heavy · claude-opus-5-5", fable: "Extreme · claude-fable-5-2" },
      },
      { id: "freellmapi", label: "FreeLLMAPI", selectable: false, models: tierModels, model_labels: comboLabels },
      { id: "omniroute", label: "OmniRoute", selectable: false, models: tierModels, model_labels: comboLabels },
    ];
  },
};
