import { atom, read, update } from 'claude-code'
import type { EngineInterface, Register, TurnStepInput } from 'claude-code'

import type { EffortChoice, ModelChoice, ModelTier } from '../types'

const model = atom({ plugin: 'tier-picker', key: 'model' } as const, 'off')
const effort = atom({ plugin: 'tier-picker', key: 'effort' } as const, 'off')
const picked = atom({ plugin: 'tier-picker', key: 'picked' } as const, null)

const MODELS: readonly ModelChoice[] = ['off', 'auto', 'opus', 'sonnet', 'haiku', 'fable']
const EFFORTS: readonly EffortChoice[] = ['off', 'low', 'medium', 'high', 'xhigh', 'max']

/** What one turn sends in place of the session's own model and effort. */
type Plan = { model?: ModelTier; effort?: Exclude<EffortChoice, 'off'> }

const ROUTER = [
  'You choose the model for a coding assistant request. Answer with one word only.',
  'haiku: a lookup, a short question, a rename or another trivial step.',
  'sonnet: ordinary coding, a normal bug fix, tests, documentation.',
  'opus: architecture, hard debugging, a large change across files, or high risk.',
].join('\n')

/**
 * Asks the haiku tier which tier fits the prompt. `auto` never picks fable, the most expensive one.
 * Sonnet when there is no usable answer.
 */
async function route($: EngineInterface, text: string): Promise<ModelTier> {
  try {
    const reply = await $.model.complete({
      model: 'haiku',
      system: ROUTER,
      prompt: text.slice(0, 4000),
      maxTokens: 16,
      effort: 'low',
      timeoutMs: 8000,
    })
    const word = reply.isAnswered ? /\b(haiku|sonnet|opus)\b/i.exec(reply.text)?.[1] : undefined

    return (word?.toLowerCase() as ModelTier | undefined) ?? 'sonnet'
  } catch {
    return 'sonnet'
  }
}

/** The choices of this moment, as the changes the next turn makes. */
async function planFor($: EngineInterface, text: string): Promise<Plan> {
  const plan: Plan = {}

  // The rows are drawn in the terminal only. Elsewhere no choice may act unseen.
  if (!(await $.session.surfaces()).includes('terminal')) {
    return plan
  }

  const choice = await read($, model)
  const level = await read($, effort)

  if (choice === 'auto') {
    // A continued turn carries no new text: it stays on the tier picked before.
    const last = await read($, picked)
    const tier = text.trim() === '' && last !== null ? last : await route($, text)
    await update($, picked, () => tier)
    plan.model = tier
  } else if (choice !== 'off') {
    plan.model = choice
  }

  if (level !== 'off') {
    plan.effort = level
  }

  return plan
}

export const register: Register = on => {
  // Fixed when the turn starts, so a click during a turn never mixes two models inside it.
  const plans = new Map<string, Plan>()

  on('turn.start', async ($, e, next) => {
    // Subagents keep the model and effort their definition gave them.
    if (e.agentId === undefined) {
      plans.set(e.turnId, await planFor($, e.text))
    }

    return next(e)
  })

  on('turn.step', async function* ($, e, next) {
    const plan = e.agentId === undefined ? plans.get(e.turnId) : undefined
    const request: TurnStepInput = { ...e, ...plan }

    return yield* next(request)
  })

  on('turn.complete', ($, e, next) => {
    plans.delete(e.turnId)

    return next(e)
  })

  on('ui.render', { component: 'AbovePrompt' }, async ($, e, next) => {
    // Terminal only: the desktop app and the editors have model and effort controls of their own.
    if (e.props.hasSurvey || e.surface !== 'terminal') {
      return next(e)
    }

    const { Box, Button, Text } = $.ui.resolve(e)
    const choice = await read($, model)
    const level = await read($, effort)
    const tier = await read($, picked)

    /** One labelled line of choices; the selected one is drawn as the pressed button. */
    const row = <T extends string>(
      title: string,
      options: readonly T[],
      selected: T,
      select: (value: T) => Promise<unknown>,
      note = '',
    ) => (
      <Box key={title} flexDirection="row" flexWrap="wrap" columnGap={1}>
        <Text dimColor>{title.padEnd(6)}</Text>
        {options.map(option =>
          option === selected ? (
            <Button key={`${title}-${option}`} label={option} variant="primary" onPress={() => select(option)} />
          ) : (
            <Button key={`${title}-${option}`} label={option} plain dimColor onPress={() => select(option)} />
          ),
        )}
        {note === '' ? null : <Text dimColor>{note}</Text>}
      </Box>
    )

    return (
      <Box flexDirection="column">
        {row(
          'model',
          MODELS,
          choice,
          value => update($, model, () => value),
          choice === 'auto' && tier !== null ? `last: ${tier}` : '',
        )}
        {row('effort', EFFORTS, level, value => update($, effort, () => value))}
      </Box>
    )
  })
}
