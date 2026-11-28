import { atom, read, update } from 'claude-code'
import type { EngineInterface, Register, SessionContextUsage } from 'claude-code'

import type { Fill } from '../types'

const fill = atom({ plugin: 'context-bar', key: 'fill' } as const, null)

/** The widest and the narrowest bar, and the cells the words beside it need. */
const WIDEST = 30
const NARROWEST = 10
const WORDS = 32

/** Percent from which the bar changes colour. The percent is written too, so colour is not the only sign. */
const HIGH = 70
const FULL = 90

const short = (tokens: number): string =>
  tokens < 1000 ? `${tokens}` : `${(tokens / 1000).toFixed(tokens < 10_000 ? 1 : 0)}k`

async function keep($: EngineInterface, context: SessionContextUsage): Promise<void> {
  const next: Fill = { window: context.window, tokens: context.tokens }
  await update($, fill, () => next)
}

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    const result = await next(e)
    await keep($, (await $.session.usage()).context)

    return result
  })

  on('session.measure', async ($, e, next) => {
    await keep($, e.context)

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

    // Terminal only: the desktop app and the editors show the context themselves.
    if (measured === null || measured.window <= 0 || e.props.hasSurvey || e.surface !== 'terminal') {
      return next(e)
    }

    const { Box, Text } = $.ui.resolve(e)
    const { window, tokens } = measured
    const percent = Math.round(((tokens ?? 0) / window) * 100)
    const width = Math.max(NARROWEST, Math.min(WIDEST, e.props.bodyColumns - WORDS))
    const used = Math.max(0, Math.min(width, Math.round((percent / 100) * width)))
    const color = percent >= FULL ? 'error' : percent >= HIGH ? 'warning' : 'success'

    return (
      <Box flexDirection="row" columnGap={1}>
        <Text dimColor>context</Text>
        <Box flexDirection="row">
          <Text color={color}>{'█'.repeat(used)}</Text>
          <Text dimColor>{'░'.repeat(width - used)}</Text>
        </Box>
        <Text>
          {tokens === undefined ? `no reading yet · ${short(window)}` : `${percent}% · ${short(tokens)} / ${short(window)}`}
        </Text>
      </Box>
    )
  })
}
