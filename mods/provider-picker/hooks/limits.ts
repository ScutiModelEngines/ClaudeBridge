import { atom, read, update } from 'claude-code'
import type { EngineInterface, Register, SessionContextUsage } from 'claude-code'

import type { Fill, Limit, Route } from '../types'

const fill = atom({ plugin: 'provider-picker', key: 'fill' } as const, null)
const plan = atom({ plugin: 'provider-picker', key: 'plan' } as const, null)
const route = atom({ plugin: 'provider-picker', key: 'route' } as const, null)
const worked = atom({ plugin: 'provider-picker', key: 'worked' } as const, [] as Route[])
let turnStarted = 0

/** How often the plan limits are read again: the countdown moves, and other sessions use the same plan. */
const EVERY = 60_000
/** How often FreeRouter is asked which source and model answer this session; a failover can change it mid-turn. */
const ROUTE_EVERY = 2_000

export const shortTokens = (tokens: number): string =>
  tokens < 1000 ? `${tokens}` : tokens < 999_500 ? `${(tokens / 1000).toFixed(tokens < 10_000 ? 1 : 0)}k`
    : `${(tokens / 1_000_000).toFixed(1)}M`

export const nameOf = (minutes: number): string => {
  if (minutes === 10_080) {
    return 'weekly'
  }

  return minutes % 1440 === 0 ? `${minutes / 1440} day` : `${Math.round(minutes / 60)} hour`
}

export const span = (seconds: number): string => {
  const minutes = Math.ceil(seconds / 60)
  const days = Math.floor(minutes / 1440)
  const hours = Math.floor(minutes / 60)

  if (days > 0) {
    return `${days}d ${hours % 24}h`
  }

  return hours > 0 ? `${hours}h ${minutes % 60}m` : `${minutes}m`
}

const isLimit = (value: unknown): value is Limit => {
  const limit = value as Partial<Limit> | null

  return (
    typeof limit?.used_percent === 'number' &&
    typeof limit.window_minutes === 'number' &&
    (limit.resets_at === null || typeof limit.resets_at === 'number')
  )
}

async function keep($: EngineInterface, context: SessionContextUsage): Promise<void> {
  const next: Fill = { window: context.window, tokens: context.tokens }
  await update($, fill, () => next)
}

/** Reads the plan limits from the bridge. A bridge that does not answer leaves the last reading. */
async function readPlan($: EngineInterface): Promise<void> {
  const base = await $.env.get('ANTHROPIC_BASE_URL')

  // The address can temporarily be the dead end while switching, even with Codex still selected.
  if (base === undefined || !/^http:\/\/127\.0\.0\.1:\d+$/.test(base) || base === 'http://127.0.0.1:9' ||
      await $.env.get('CLAUDE_CODE_BRIDGE_PROVIDER') !== 'codex' || await $.env.get('CLAUDE_CODE_BRIDGE_ROUTER')) {
    return
  }

  try {
    const reply = await $.http.fetch(`${base}/quota`)
    const windows: unknown = reply.ok ? JSON.parse(reply.text).windows : undefined

    if (Array.isArray(windows)) {
      const at = await $.clock.now()
      await update($, plan, () => ({ at, limits: windows.filter(isLimit) }))
    }
  } catch {
    // The bridge is closed or answered with something else.
  }
}

const asRoute = (value: unknown): Route | null => {
  const found = value as Partial<Route> | null
  return found && typeof found === 'object' && typeof found.source === 'string' && typeof found.model === 'string'
    ? { source: found.source, model: found.model } : null
}

/** Asks the bridge about this session's FreeRouter routes; null on another provider or when it does not answer. */
async function askRoutes($: EngineInterface): Promise<{ route: unknown; answered: unknown } | null | undefined> {
  const base = await $.env.get('ANTHROPIC_BASE_URL')
  const origin = /^(http:\/\/127\.0\.0\.1:\d+)\/freemodels$/.exec(base ?? '')?.[1]
  if (!origin || await $.env.get('CLAUDE_CODE_BRIDGE_PROVIDER') !== 'freemodels') return null
  try {
    // The bridge knows a session by Claude Code's session id, which is the transcript's file name.
    const { transcriptPath } = await $.session.info()
    const session = /([A-Za-z0-9._-]+)\.jsonl$/.exec(transcriptPath ?? '')?.[1]
    if (!session) return undefined
    const reply = await $.http.fetch(`${origin}/freemodels/route?session=${encodeURIComponent(session)}`)
    return reply.ok ? JSON.parse(reply.text) : undefined
  } catch {
    return undefined // the bridge is closed or answered with something else
  }
}

/** Reads which FreeRouter source and model answer this session. Other providers clear it. */
async function readRoute($: EngineInterface): Promise<void> {
  const reply = await askRoutes($)
  if (reply === undefined) return
  const next = reply === null ? null : asRoute(reply.route)
  const last = await read($, route)
  if (last?.source !== next?.source || last?.model !== next?.model) await update($, route, () => next)
}

/** A main turn starts: the band's list of answering routes starts over. Called from model.ts's turn.start. */
export async function startWorked($: EngineInterface): Promise<void> {
  if (await $.env.get('CLAUDE_CODE_BRIDGE_PROVIDER') !== 'freemodels') return
  turnStarted = await $.clock.now()
  if ((await read($, worked) ?? []).length) await update($, worked, () => [])
}

/** A main turn ended: list what answered it. Called from model.ts's turn.complete. */
export async function finishWorked($: EngineInterface): Promise<void> {
  await readWorked($, turnStarted)
}

/** When a turn ends: every source and model that answered since it started, in first-answer order. */
async function readWorked($: EngineInterface, since: number): Promise<void> {
  const reply = await askRoutes($)
  const answered = reply && Array.isArray(reply.answered) ? reply.answered : []
  const list: (Route & { samples: number })[] = []
  for (const item of answered as { at?: unknown; tokens_per_s?: unknown; input_tokens?: unknown; output_tokens?: unknown }[]) {
    const each = asRoute(item)
    if (!each || typeof item.at !== 'number' || item.at * 1000 < since) continue
    let seen = list.find(old => old.source === each.source && old.model === each.model)
    if (!seen) list.push(seen = { ...each, tokens_per_s: null, samples: 0 })
    for (const key of ['input_tokens', 'output_tokens'] as const) {
      const tokens = item[key] // an older FreeRouter names none
      if (typeof tokens === 'number' && tokens > 0) seen[key] = (seen[key] ?? 0) + tokens
    }
    // A route that answered several times shows the average of the answers the bridge could time.
    if (typeof item.tokens_per_s === 'number' && item.tokens_per_s > 0) {
      if (seen.samples) {
        seen.min = Math.min(seen.min ?? seen.tokens_per_s!, item.tokens_per_s)
        seen.max = Math.max(seen.max ?? seen.tokens_per_s!, item.tokens_per_s)
      }
      seen.tokens_per_s = Math.round(10 * ((seen.tokens_per_s ?? 0) * seen.samples + item.tokens_per_s) / ++seen.samples) / 10
    }
  }
  await update($, worked, () => list.map(({ samples, ...each }) => each))
}

export async function refreshContext($: EngineInterface): Promise<void> {
  await keep($, (await $.session.usage()).context)
}

export async function startLimits($: EngineInterface): Promise<void> {
  await refreshContext($)
  await readPlan($)
  $.clock.every(EVERY, () => void readPlan($))
  $.clock.every(ROUTE_EVERY, () => void readRoute($))
}

export const registerLimits: Register = on => {
  // Raised after a response: the bridge has just heard the plan use.
  on('session.measure', async ($, e, next) => {
    await keep($, e.context)
    await readPlan($)

    return next(e)
  })

  // These empty the conversation before any response measures it again.
  on('command.run', { command: ['clear', 'compact'] }, async ($, e, next) => {
    const result = await next(e)
    await refreshContext($)

    return result
  })
}
