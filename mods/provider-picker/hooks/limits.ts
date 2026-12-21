import { atom, read, update } from 'claude-code'
import type { EngineInterface, Register, SessionContextUsage } from 'claude-code'

import type { Fill, Limit, Route } from '../types'

const fill = atom({ plugin: 'provider-picker', key: 'fill' } as const, null)
const plan = atom({ plugin: 'provider-picker', key: 'plan' } as const, null)
const route = atom({ plugin: 'provider-picker', key: 'route' } as const, null)

/** How often the plan limits are read again: the countdown moves, and other sessions use the same plan. */
const EVERY = 60_000
/** How often FreeModels is asked which source and model answer this session; a failover can change it mid-turn. */
const ROUTE_EVERY = 2_000

export const shortTokens = (tokens: number): string =>
  tokens < 1000 ? `${tokens}` : `${(tokens / 1000).toFixed(tokens < 10_000 ? 1 : 0)}k`

export const nameOf = (minutes: number): string => {
  if (minutes === 10_080) {
    return 'weekly'
  }

  return minutes % 1440 === 0 ? `${minutes / 1440} day` : `${Math.round(minutes / 60)} hour`
}

/** `5d 3h`, `2h 14m` or `14m`, rounded up to the minute. */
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

/** Reads which FreeModels source and model answer this session. Other providers clear it. */
async function readRoute($: EngineInterface): Promise<void> {
  const base = await $.env.get('ANTHROPIC_BASE_URL')
  const origin = /^(http:\/\/127\.0\.0\.1:\d+)\/freemodels$/.exec(base ?? '')?.[1]
  if (!origin || await $.env.get('CLAUDE_CODE_BRIDGE_PROVIDER') !== 'freemodels') {
    if (await read($, route) !== null) await update($, route, () => null)
    return
  }
  try {
    // The bridge knows a session by Claude Code's session id, which is the transcript's file name.
    const { transcriptPath } = await $.session.info()
    const session = /([A-Za-z0-9._-]+)\.jsonl$/.exec(transcriptPath ?? '')?.[1]
    if (!session) return
    const reply = await $.http.fetch(`${origin}/freemodels/route?session=${encodeURIComponent(session)}`)
    const found: unknown = reply.ok ? JSON.parse(reply.text).route : undefined
    const next = found && typeof found === 'object' && typeof (found as Route).source === 'string' &&
      typeof (found as Route).model === 'string' ? { source: (found as Route).source, model: (found as Route).model } : null
    const last = await read($, route)
    if (last?.source !== next?.source || last?.model !== next?.model) await update($, route, () => next)
  } catch {
    // The bridge is closed or answered with something else: keep the last reading.
  }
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
