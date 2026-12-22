import { clock, spoken } from "../lib/format";
import { modelLabel, providerLabel, type ProviderRow } from "../lib/labels";
import type { SessionMessage, WorkedEntry } from "../store/types";

export const rateLabel = (rate: number): string => `${Math.round(rate)} tok/s`;

type Speed = {model: string; tokens_per_s: number | null; estimated?: boolean; min?: number; max?: number};
const range = ({min, max}: Speed): string => min && max ? ` (min ${Math.round(min)}, max ${Math.round(max)})` : "";
export const speedLabel = (speed: Speed): string =>
  speed.tokens_per_s ? (speed.estimated ? "~" : "") + rateLabel(speed.tokens_per_s) + range(speed) : "";
export type AnsweredBy = {name: string; full: string; source: string; rate: string};
export type TurnSummary = {time: string; at: string; providerId: string; provider: string; model: string; rate: string; answered: AnsweredBy[]};

// The closing line under a turn's last answer.
export function turnSummary(done: NonNullable<SessionMessage["done"]>, providers: ProviderRow[]): TurnSummary {
  const worked = (Array.isArray(done.worked) ? done.worked : []) as WorkedEntry[];
  const speeds = (Array.isArray(done.speeds) ? done.speeds : []) as Speed[];
  const answer = (model: string, rate: string, source = ""): AnsweredBy => ({
    // Routers prefix the vendor path ("xkiro/qwen/qwen3:free"): the last part names the model.
    name: model.split("/").pop() || model, full: [source, model].filter(Boolean).join(" · "), source, rate,
  });
  const providerId = String(done.provider ?? "");
  // FreeRouter: every source and model that answered during the turn, in the order they first answered.
  const answered = worked.length ? worked.map((each) => answer(each.model, speedLabel(each), each.source))
    : providerId === "freemodels" ? [] : speeds.length ? speeds.map((each) => answer(each.model, speedLabel(each)))
    : done.model ? [answer(modelLabel(providers, providerId, String(done.model)), "")] : [];
  return {
    time: spoken(Number(done.duration_s ?? 0)),
    at: done.finished_at == null ? "" : clock(done.finished_at as number),
    providerId, provider: providerLabel(providerId, providers),
    model: providerId === "freemodels" || !answered.length ? modelLabel(providers, providerId, String(done.model ?? "")) : "", // else the tags name it
    rate: !answered.length && speeds[0] ? speedLabel(speeds[0]) : "",
    answered,
  };
}
