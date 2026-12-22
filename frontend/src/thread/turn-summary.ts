import { clock, spoken } from "../lib/format";
import { modelLabel, providerLabel, type ProviderRow } from "../lib/labels";
import type { SessionMessage, WorkedEntry } from "../store/types";

export const rateLabel = (rate: number): string => `${Math.round(rate)} tok/s`;

type Speed = {model: string; tokens_per_s: number | null};

// The closing line under a turn's last answer.
export function turnSummary(done: NonNullable<SessionMessage["done"]>, providers: ProviderRow[]): string {
  const worked = (Array.isArray(done.worked) ? done.worked : []) as WorkedEntry[];
  const speeds = (Array.isArray(done.speeds) ? done.speeds : []) as Speed[];
  const withRate = (name: string, rate: number | null) => rate ? `${name} ${rateLabel(rate)}` : name;
  // FreeRouter: every source and model that answered during the turn, in the order they first answered.
  const via = worked.length
    ? "via " + worked.map((each) => withRate(`${each.source} · ${each.model}`, each.tokens_per_s)).join(", ")
    : !speeds.length ? ""
    : speeds.length === 1 ? rateLabel(speeds[0].tokens_per_s ?? 0)
    : speeds.map((each) => withRate(each.model, each.tokens_per_s)).join(", ");
  const provider = String(done.provider ?? "");
  return ["Replied in " + spoken(Number(done.duration_s ?? 0)),
    done.finished_at == null ? "" : clock(done.finished_at as number),
    [providerLabel(provider, providers), modelLabel(providers, provider, String(done.model ?? "")), via]
      .filter(Boolean).join(" · ")].filter(Boolean).join(" · ");
}
