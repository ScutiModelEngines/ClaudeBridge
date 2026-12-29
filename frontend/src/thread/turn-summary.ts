import { clock, shortCount, spoken } from "../lib/format";
import { modelLabel, providerLabel, type ProviderRow } from "../lib/labels";
import type { SessionMessage, WorkedEntry } from "../store/types";

export const rateLabel = (rate: number): string => `${Math.round(rate)} tok/s`;

type Used = {input_tokens?: number; output_tokens?: number};
type Speed = Used & {model: string; tokens_per_s: number | null; estimated?: boolean; min?: number; max?: number};
const range = ({min, max}: Speed): string => min && max ? ` (min ${Math.round(min)}, max ${Math.round(max)})` : "";
export const speedLabel = (speed: Speed): string =>
  speed.tokens_per_s ? (speed.estimated ? "~" : "") + rateLabel(speed.tokens_per_s) + range(speed) : "";
export type AnsweredBy = {name: string; full: string; source: string; rate: string; tokens: string};
export type TurnSummary = {time: string; tokens: string; at: string; providerId: string; provider: string; model: string; rate: string; answered: AnsweredBy[]};

type Done = NonNullable<SessionMessage["done"]>;

/** "1.8M in, 12k out"; empty on lines saved before these were counted. */
const flowLabel = ({input_tokens: input, output_tokens: output}: Used): string =>
  [input ? `${shortCount(input)} in` : "", output ? `${shortCount(output)} out` : ""].filter(Boolean).join(", ");

/** The tokens of one turn, or of all its closing lines: a request steered midway has several. */
export function tokensLabel(done: Done[]): string {
  const total = done.reduce((sum, each) => sum + Number(each.tokens ?? 0), 0);
  return total ? `${shortCount(total)} tokens` : "";
}

export function turnSummary(done: Done, providers: ProviderRow[]): TurnSummary {
  const worked = (Array.isArray(done.worked) ? done.worked : []) as WorkedEntry[];
  const speeds = (Array.isArray(done.speeds) ? done.speeds : []) as Speed[];
  const answer = (model: string, rate: string, used: Used = {}, source = ""): AnsweredBy => ({
    // Routers prefix the vendor path ("xkiro/qwen/qwen3:free"): the last part names the model.
    name: model.split("/").pop() || model, full: [source, model].filter(Boolean).join(" · "), source, rate, tokens: flowLabel(used),
  });
  const total = Number(done.tokens ?? 0), output = Number(done.tokens_output ?? 0);
  const flow = output ? flowLabel({input_tokens: total - output, output_tokens: output}) : "";
  const providerId = String(done.provider ?? "");
  // FreeRouter: every source and model that answered during the turn, in the order they first answered.
  const answered = worked.length ? worked.map((each) => answer(each.model, speedLabel(each), each, each.source))
    : providerId === "freemodels" ? [] : speeds.length ? speeds.map((each) => answer(each.model, speedLabel(each), each))
    : done.model ? [answer(modelLabel(providers, providerId, String(done.model)), "")] : [];
  return {
    time: spoken(Number(done.duration_s ?? 0)),
    tokens: tokensLabel([done]) + (flow && ` (${flow})`),
    at: done.finished_at == null ? "" : clock(done.finished_at as number),
    providerId, provider: providerLabel(providerId, providers),
    model: providerId === "freemodels" || !answered.length ? modelLabel(providers, providerId, String(done.model ?? "")) : "", // else the tags name it
    rate: !answered.length && speeds[0] ? speedLabel(speeds[0]) : "",
    answered,
  };
}
