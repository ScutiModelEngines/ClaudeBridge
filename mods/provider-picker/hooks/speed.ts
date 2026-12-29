import { atom, update } from 'claude-code'
import type { EngineInterface, HookStream, TurnStepChunk, TurnStepResult, TurnUsage } from 'claude-code'

import type { Speed, Used } from '../types'
import { shortTokens } from './limits'

const speed = atom({ plugin: 'provider-picker', key: 'speed' } as const, null)
const speeds = atom({ plugin: 'provider-picker', key: 'speeds' } as const, [] as Speed[])
const tokens = atom({ plugin: 'provider-picker', key: 'tokens' } as const, 0)
const output = atom({ plugin: 'provider-picker', key: 'output' } as const, 0)
/** Every token of the running main turn, its subagents included. */
let used = 0
let written = 0
/** model -> tokens of the running main turn, also of responses too short to time */
const flows = new Map<string, { input_tokens: number; output_tokens: number }>()
/** model -> output tokens, streaming milliseconds and response rates of the running main turn */
const totals = new Map<string, { tokens: number; ms: number; rates: number[] }>()

/** Shorter responses arrive in whole parts and give no honest rate. */
const MIN_SPAN_MS = 500
/** Fewer output tokens are too noisy to be a slowest or fastest response. */
const MIN_RANGE_TOKENS = 50

export const rateLabel = (rate: number): string => `${Math.round(rate)} tok/s`
export const withRate = (name: string, rate?: number | null, min?: number, max?: number): string => {
  if (!rate) return name
  const range = min && max ? ` (min ${Math.round(min)}, max ${Math.round(max)})` : ''
  return `${name} ${rateLabel(rate)}${range}`
}

/** "1.8M in, 12k out"; empty when nothing was counted. */
export const flowLabel = ({ input_tokens: input, output_tokens: out }: Used): string =>
  [input ? `${shortTokens(input)} in` : '', out ? `${shortTokens(out)} out` : ''].filter(Boolean).join(', ')

function count(usage: TurnUsage): void {
  const input = usage.input_tokens + usage.cache_read_input_tokens + usage.cache_creation_input_tokens
  used += input + usage.output_tokens
  written += usage.output_tokens
  if (!usage.model || usage.model === '<synthetic>') return
  const flow = flows.get(usage.model) ?? { input_tokens: 0, output_tokens: 0 }
  flows.set(usage.model, { input_tokens: flow.input_tokens + input, output_tokens: flow.output_tokens + usage.output_tokens })
}

async function note($: EngineInterface, usage: TurnUsage | null, first: number | undefined): Promise<void> {
  if (!usage || first === undefined || usage.output_tokens <= 0 || !usage.model || usage.model === '<synthetic>') return
  const ms = await $.clock.now() - first
  if (ms < MIN_SPAN_MS) return
  const total = totals.get(usage.model) ?? { tokens: 0, ms: 0, rates: [] }
  const next: Speed = { model: usage.model, tokens_per_s: Math.round(usage.output_tokens * 10_000 / ms) / 10 }
  const rates = usage.output_tokens < MIN_RANGE_TOKENS ? total.rates : [...total.rates, next.tokens_per_s]
  totals.set(usage.model, { tokens: total.tokens + usage.output_tokens, ms: total.ms + ms, rates })
  await update($, speed, () => next)
}

/** Passes a step's response through unchanged and times it from its first piece to its stop. */
export async function* measure($: EngineInterface,
  stream: HookStream<TurnStepChunk, TurnStepResult>): AsyncGenerator<TurnStepChunk, TurnStepResult> {
  let first: number | undefined
  for (;;) {
    const step = await stream.next()
    if (step.done) return step.value
    const chunk = step.value
    if (first === undefined && (chunk.kind === 'text' || chunk.kind === 'thinking' || chunk.kind === 'tool' ||
        chunk.kind === 'input')) first = await $.clock.now()
    if (chunk.kind === 'stop') {
      if (chunk.usage) count(chunk.usage)
      await note($, chunk.usage, first)
    }
    yield chunk
  }
}

/** A main turn starts: the live rate and the turn's averages start over. */
export async function startSpeed($: EngineInterface): Promise<void> {
  totals.clear()
  flows.clear()
  used = written = 0
  await update($, speed, () => null)
}

/** A main turn ended: each model's average rate over it and the tokens it used, for the band. */
export async function finishSpeed($: EngineInterface): Promise<void> {
  const list: Speed[] = [...flows].map(([model, flow]) => {
    const { tokens, ms, rates } = totals.get(model) ?? { tokens: 0, ms: 1, rates: [] }
    return {
      model, tokens_per_s: Math.round(tokens * 10_000 / ms) / 10, ...flow,
      ...(rates.length > 1 ? { min: Math.min(...rates), max: Math.max(...rates) } : {}),
    }
  })
  totals.clear()
  await update($, speeds, () => list)
  await update($, tokens, () => used)
  await update($, output, () => written)
}
