import { atom, read, update } from 'claude-code'
import type { EngineInterface, Register, SessionContextUsage } from 'claude-code'

import type { Fill, Limit } from '../types'

const fill = atom({ plugin: 'context-bar', key: 'fill' } as const, null)
const plan = atom({ plugin: 'context-bar', key: 'plan' } as const, null)

/** The widest and the narrowest bar, and the cells the label and the words beside it need. */
const WIDEST = 30
const NARROWEST = 10
const WORDS = 32

/** Percent from which a bar changes colour. The percent is written too, so colour is not the only sign. */
const HIGH = 70
const FULL = 90

/** How often the plan limits are read again: the countdown moves, and other sessions use the same plan. */
const EVERY = 60_000

const short = (tokens: number): string =>
  tokens < 1000 ? `${tokens}` : `${(tokens / 1000).toFixed(tokens < 10_000 ? 1 : 0)}k`

const nameOf = (minutes: number): string => {
  if (minutes === 10_080) {
    return 'weekly'
  }

  return minutes % 1440 === 0 ? `${minutes / 1440} day` : `${Math.round(minutes / 60)} hour`
}

/** `5d 3h`, `2h 14m` or `14m`, rounded up to the minute. */
const span = (seconds: number): string => {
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

/** Whether the session's requests go to the local bridge; the provider mod can change that while it runs. */
async function isOnBridge($: EngineInterface): Promise<boolean> {
  const base = await $.env.get('ANTHROPIC_BASE_URL')

  return !(await $.env.get('CLAUDE_CODE_BRIDGE_ROUTER')) && base?.startsWith('http://127.0.0.1:') === true
}

/** Reads the plan limits from the bridge. A bridge that does not answer leaves the last reading. */
async function readPlan($: EngineInterface): Promise<void> {
  const base = await $.env.get('ANTHROPIC_BASE_URL')

  // Only the local bridge serves this: never ask any other server.
  if (!(await isOnBridge($)) || base === undefined) {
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

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    const result = await next(e)
    await keep($, (await $.session.usage()).context)
    await readPlan($)
    $.clock.every(EVERY, () => void readPlan($))

    return result
  })

  // Raised after a response: the bridge has just heard the plan use.
  on('session.measure', async ($, e, next) => {
    await keep($, e.context)
    await readPlan($)

    return next(e)
  })

  // These empty the conversation or change the window before any response measures it again.
  on('command.run', { command: ['clear', 'compact', 'model'] }, async ($, e, next) => {
    const result = await next(e)
    await keep($, (await $.session.usage()).context)

    return result
  })

  on('ui.render', { component: 'AbovePrompt' }, async ($, e, next) => {
    const measured = await read($, fill)

    // Terminal only: the desktop app and the editors show these themselves.
    if (measured === null || measured.window <= 0 || e.props.hasSurvey || e.surface !== 'terminal') {
      return next(e)
    }

    const { Box, Text } = $.ui.resolve(e)
    const reading = await read($, plan)
    const width = Math.max(NARROWEST, Math.min(WIDEST, e.props.bodyColumns - WORDS))

    const line = (label: string, percent: number, words: string) => {
      const used = Math.max(0, Math.min(width, Math.round((percent / 100) * width)))
      const color = percent >= FULL ? 'error' : percent >= HIGH ? 'warning' : 'success'

      return (
        <Box key={label} flexDirection="row" columnGap={1}>
          <Text dimColor>{label.padEnd(7)}</Text>
          <Box flexDirection="row">
            <Text color={color}>{'█'.repeat(used)}</Text>
            <Text dimColor>{'░'.repeat(width - used)}</Text>
          </Box>
          <Text>{words}</Text>
        </Box>
      )
    }

    const limitLine = ({ used_percent, window_minutes, resets_at }: Limit, at: number) => {
      const left = resets_at === null ? null : resets_at - at / 1000

      // Past its reset the figure belongs to the window that ended.
      if (left !== null && left <= 0) {
        return line(nameOf(window_minutes), 0, 'reset · no new reading')
      }

      const percent = Math.round(used_percent)
      const until = left === null ? '' : ` · resets in ${span(left)}`

      return line(nameOf(window_minutes), percent, `${percent}%${until}`)
    }

    const { window, tokens } = measured
    const percent = Math.round(((tokens ?? 0) / window) * 100)

    return (
      <Box flexDirection="column">
        {line(
          'context',
          percent,
          tokens === undefined ? `no reading yet · ${short(window)}` : `${percent}% · ${short(tokens)} / ${short(window)}`,
        )}
        {!(await isOnBridge($)) ? null : reading === null || reading.limits.length === 0 ? (
          <Text dimColor>limits  shown after the first answer</Text>
        ) : (
          reading.limits.map(limit => limitLine(limit, reading.at))
        )}
      </Box>
    )
  })
}
