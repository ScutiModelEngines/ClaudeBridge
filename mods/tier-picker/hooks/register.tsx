import { atom, read, update } from 'claude-code'
import type { EngineInterface, Register } from 'claude-code'

import type { EffortLevel, ModelTier } from '../types'

const auto = atom({ plugin: 'tier-picker', key: 'auto' } as const, false)
const picked = atom({ plugin: 'tier-picker', key: 'picked' } as const, null)
const tier = atom({ plugin: 'tier-picker', key: 'tier' } as const, null)
const level = atom({ plugin: 'tier-picker', key: 'level' } as const, null)
const models = atom({ plugin: 'tier-picker', key: 'models' } as const, null)

const TIERS: readonly ModelTier[] = ['opus', 'sonnet', 'haiku', 'fable']
const LEVELS: readonly EffortLevel[] = ['low', 'medium', 'high', 'xhigh', 'max']

/** The row's names of the tiers, from the smallest up. Commands still take Claude Code's own names. */
const SHOWN: readonly ModelTier[] = ['haiku', 'sonnet', 'opus', 'fable']
const NAMES: Record<ModelTier, string> = { haiku: 'light', sonnet: 'standard', opus: 'heavy', fable: 'extreme' }
/** The longest model id the row shows whole; of a longer one it shows the end, which tells models apart. */
const LONGEST = 26

/** The model of a tier as the row shows it. With none set (the Claude choice) it is Claude's own tier model. */
function shortId(id: string | undefined, tier: ModelTier): string {
  const shown = id === undefined || id === '' ? tier : id

  return shown.length > LONGEST ? `…${shown.slice(1 - LONGEST)}` : shown
}

const ROUTER = [
  'You choose the model for a coding assistant request. Answer with one word only.',
  'haiku: a lookup, a short question, a rename or another trivial step.',
  'sonnet: ordinary coding, a normal bug fix, tests, documentation.',
  'opus: architecture, hard debugging, a large change across files, or high risk.',
].join('\n')

const asLevel = (value: unknown): EffortLevel | undefined => LEVELS.find(each => each === value)

async function tierModels($: EngineInterface): Promise<Record<ModelTier, string | undefined>> {
  return {
    opus: await $.env.get('ANTHROPIC_DEFAULT_OPUS_MODEL'),
    sonnet: await $.env.get('ANTHROPIC_DEFAULT_SONNET_MODEL'),
    haiku: await $.env.get('ANTHROPIC_DEFAULT_HAIKU_MODEL'),
    fable: await $.env.get('ANTHROPIC_DEFAULT_FABLE_MODEL'),
  }
}

/**
 * The tier of a model: named in its id, or set for that tier in the environment (a gateway's models).
 * Two tiers can share one model; `prefer`, the tier asked for last, then wins.
 */
async function tierOf($: EngineInterface, id: string, prefer: string | null): Promise<ModelTier | null> {
  const name = id.toLowerCase().split('[')[0] ?? ''
  const models = await tierModels($)

  const matches = TIERS.filter(each => models[each]?.toLowerCase() === name)

  return matches.find(each => each === prefer) ?? matches.find(each => each === 'sonnet') ??
    matches[0] ?? TIERS.find(each => name.includes(each)) ?? null
}

async function requestModel($: EngineInterface, model: string): Promise<string> {
  const alias = TIERS.find(each => each === model)
  return alias === undefined ? model : (await tierModels($))[alias] ?? model
}

/** Reads which model each tier stands for; a switch of the provider changes them. */
async function showTierModels($: EngineInterface): Promise<void> {
  const next = await tierModels($)
  await update($, models, () => next)
}

/** Reads the session's model again and marks its tier. `asked` is the argument of a `/model` just run. */
async function showModel($: EngineInterface, asked = ''): Promise<void> {
  const prefer = TIERS.find(each => each === asked.trim().toLowerCase()) ?? (await read($, tier))
  const current = await tierOf($, await $.session.model(), prefer)
  await update($, tier, () => current)
  await showTierModels($)
}

/** Marks the level that the output of `/effort` reports; other output (a cancel) changes nothing. */
async function showEffort($: EngineInterface, output: string | undefined): Promise<void> {
  const set = asLevel(/effort level (?:set )?to (\w+)/i.exec(output ?? '')?.[1]?.toLowerCase())

  if (set !== undefined) {
    await update($, level, () => set)
  }
}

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

export const register: Register = on => {
  // The tier `auto` chose for a turn, fixed at its start so one turn never mixes two models.
  const routed = new Map<string, ModelTier>()
  let sentModel: string | undefined

  // Claude Code runs this hook with the new transcript path after /clear as well as at launch.
  on('classic.SessionStart', async ($, e, next) => {
    const provider = await $.env.get('CLAUDE_CODE_BRIDGE_ROUTER')
    if (provider && e.transcript_path && (e.source === 'startup' || e.source === 'clear')) {
      await $.fs.write(`${e.transcript_path.replace(/\.jsonl$/, '')}/ccb-providers/origin`, provider)
    }
    sentModel = undefined
    return next(e)
  })

  // Record by transcript UUID so later resumes on another provider never change an earlier answer's identity.
  on('session.append', async ($, e, next) => {
    if (e.agentId === undefined && e.message.type === 'assistant' && e.origin.kind === 'model' &&
        e.origin.model !== '<synthetic>') {
      const provider = await $.env.get('CLAUDE_CODE_BRIDGE_ROUTER')
      if (provider) {
        const { transcriptPath } = await $.session.info()
        if (transcriptPath) {
          const model = sentModel ?? await requestModel($, await $.session.model())
          await $.fs.write(`${transcriptPath.replace(/\.jsonl$/, '')}/ccb-providers/${e.uuid}.json`,
            JSON.stringify({ provider, model }))
        }
      }
    }
    return next(e)
  })

  on('session.start', async ($, e, next) => {
    const result = await next(e)
    await showModel($)
    // The launcher starts a session on its own level, ahead of the saved one.
    const saved = asLevel(await $.env.get('CLAUDE_CODE_BRIDGE_EFFORT'))
      ?? asLevel(await $.settings.read({ key: 'effortLevel' }))

    if (saved !== undefined) {
      await update($, level, () => saved)
    }

    return result
  })

  // A command the person types moves the rows too.
  on('command.run', { command: 'model' }, async ($, e, next) => {
    const result = await next(e)

    if (/^set model/i.test(result.text ?? '')) {
      await update($, auto, () => false)
    }

    await showModel($, e.args)

    return result
  })

  on('command.run', { command: 'effort' }, async ($, e, next) => {
    const result = await next(e)
    await showEffort($, result.text)

    return result
  })

  on('turn.start', async ($, e, next) => {
    // Subagents keep the model their definition gave them.
    if (e.agentId === undefined && (await read($, auto))) {
      // A continued turn carries no new text: it stays on the tier picked before.
      const last = await read($, picked)
      const choice = e.text.trim() === '' && last !== null ? last : await route($, e.text)
      await update($, picked, () => choice)
      routed.set(e.turnId, choice)
    }

    return next(e)
  })

  on('turn.step', async function* ($, e, next) {
    if (e.agentId !== undefined) {
      return yield* next(e)
    }

    // The request arrives with the session's own settings: the rows show what is really in force.
    const sent = asLevel(e.effort)

    if (sent !== undefined) {
      await update($, level, () => sent)
    }

    const own = await tierOf($, e.model, await read($, tier))
    await update($, tier, () => own)
    await showTierModels($)
    const choice = routed.get(e.turnId)
    if (await $.env.get('CLAUDE_CODE_BRIDGE_ROUTER')) {
      sentModel = await requestModel($, choice ?? e.model)
    }

    return yield* next(choice === undefined ? e : { ...e, model: choice })
  })

  on('turn.complete', ($, e, next) => {
    routed.delete(e.turnId)

    return next(e)
  })

  on('ui.render', { component: 'AbovePrompt' }, async ($, e, next) => {
    // Terminal only: the desktop app and the editors have model and effort controls of their own.
    if (e.props.hasSurvey || e.surface !== 'terminal') {
      return next(e)
    }

    const { Box, Button, Text } = $.ui.resolve(e)
    const isAuto = await read($, auto)
    const own = await read($, tier)
    const last = await read($, picked)
    const effort = await read($, level)
    const ids = await read($, models)

    /** One labelled line of choices; the one in force is drawn as the pressed button. */
    const row = <T extends string>(
      title: string,
      options: readonly T[],
      selected: T | null,
      select: (value: T) => Promise<unknown>,
      note = '',
      label: (value: T) => string = value => value,
      gap = 1,
    ) => (
      <Box key={title} flexDirection="row" flexWrap="wrap" columnGap={gap}>
        {/* The title and the gap after it take seven columns, so the choices of all rows line up. */}
        <Text dimColor>{title.padEnd(7 - gap)}</Text>
        {options.map(option =>
          option === selected ? (
            <Button key={`${title}-${option}`} label={label(option)} variant="primary" onPress={() => select(option)} />
          ) : (
            <Button key={`${title}-${option}`} label={label(option)} plain dimColor onPress={() => select(option)} />
          ),
        )}
        {note === '' ? null : <Text dimColor>{note}</Text>}
      </Box>
    )

    return (
      <Box flexDirection="column">
        {row(
          'model',
          ['auto', ...SHOWN] as const,
          isAuto ? 'auto' : own,
          async choice => {
            if (choice === 'auto') {
              await update($, auto, value => !value)

              return
            }

            await update($, auto, () => false)
            await $.command.run({ command: 'model', args: choice })
            await showModel($, choice)
          },
          isAuto && last !== null ? `last: ${NAMES[last]}` : '',
          choice => (choice === 'auto' ? choice : `${NAMES[choice]} · ${shortId(ids?.[choice], choice)}`),
          2,
        )}
        {row('effort', LEVELS, effort, async choice => {
          const { text } = await $.command.run({ command: 'effort', args: choice })
          await showEffort($, text)
        })}
      </Box>
    )
  })
}
