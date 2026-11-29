import { atom, read, update } from 'claude-code'
import type { EngineInterface, Register } from 'claude-code'

import type { Provider } from '../types'

const current = atom({ plugin: 'provider-picker', key: 'current' } as const, null)
const waiting = atom({ plugin: 'provider-picker', key: 'waiting' } as const, null)

const PROVIDERS: readonly Provider[] = ['codex', 'claude', 'freellmapi', 'omniroute']
const NAMES: Record<Provider, string> = {
  codex: 'Codex',
  claude: 'Claude',
  freellmapi: 'FreeLLMAPI',
  omniroute: 'OmniRoute',
}

/**
 * Nothing listens here. The address points at it while the other variables change, so no request can take one
 * provider's key or login to another.
 */
const NOWHERE = 'http://127.0.0.1:9'

/** The variables of a provider; a missing or null one is unset. */
type Variables = Record<string, string | null | undefined>

const asProvider = (value: unknown): Provider | undefined => PROVIDERS.find(each => each === value)

/** What the Claude choice runs with: the person's own address, token and key, as the session had them. */
const own: { isKept: boolean; base?: string; token?: string; key?: string } = { isKept: false }

async function keepOwn($: EngineInterface, at: string): Promise<void> {
  if (own.isKept) {
    return
  }

  own.isKept = true
  // A session that started on Codex or a router had its address and token set by the launcher.
  own.key = await $.env.get('ANTHROPIC_API_KEY')

  if (at === 'claude') {
    own.base = await $.env.get('ANTHROPIC_BASE_URL')
    own.token = await $.env.get('ANTHROPIC_AUTH_TOKEN')
  }
}

async function variablesFor($: EngineInterface, to: Provider): Promise<{ variables?: Variables; error?: string }> {
  if (to === 'claude') {
    return {
      variables: { ANTHROPIC_BASE_URL: own.base, ANTHROPIC_AUTH_TOKEN: own.token, ANTHROPIC_API_KEY: own.key },
    }
  }

  const folder = await $.env.get('CLAUDE_CODE_BRIDGE_HOME')

  try {
    // The script checks the router, or starts the bridge, which can take a while.
    const run = await $.process.run(
      ['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', `${folder}\\tools\\switch-provider.ps1`, to],
      { timeoutMs: 100_000 },
    )
    const answer = JSON.parse(run.stdout.trim().split('\n').pop() ?? '') as { variables?: Variables; error?: string }

    return answer
  } catch {
    // The reason is left out: the script's output can hold a key.
    return { error: `${NAMES[to]}: the switch script gave no answer.` }
  }
}

/** The tier of the model in force, so the switch keeps it. Sonnet when it is not known. */
async function tierNow($: EngineInterface): Promise<string> {
  const id = (await $.session.model()).toLowerCase().split('[')[0] ?? ''
  const tiers: [string, string | undefined][] = [
    ['sonnet', await $.env.get('ANTHROPIC_DEFAULT_SONNET_MODEL')],
    ['opus', await $.env.get('ANTHROPIC_DEFAULT_OPUS_MODEL')],
    ['haiku', await $.env.get('ANTHROPIC_DEFAULT_HAIKU_MODEL')],
    ['fable', await $.env.get('ANTHROPIC_DEFAULT_FABLE_MODEL')],
  ]
  const set = tiers.find(([, model]) => model?.toLowerCase() === id)
  const named = tiers.find(([tier]) => id.includes(tier))

  return (set ?? named)?.[0] ?? 'sonnet'
}

/** Points the session at the variables. Returns why Claude Code refused one, which leaves the address at nowhere. */
async function point($: EngineInterface, variables: Variables): Promise<string | undefined> {
  const of = (name: string) => (typeof variables[name] === 'string' ? variables[name] : undefined)
  const isWindowFixed = (await $.env.get('CLAUDE_CODE_BRIDGE_FIXED_WINDOW')) !== undefined
  const first = await $.env.set('ANTHROPIC_BASE_URL', NOWHERE)

  if ('deny' in first) {
    return String(first.deny)
  }

  const results = [
    await $.env.set('ANTHROPIC_AUTH_TOKEN', of('ANTHROPIC_AUTH_TOKEN')),
    await $.env.set('ANTHROPIC_API_KEY', of('ANTHROPIC_API_KEY')),
    await $.env.set('ANTHROPIC_DEFAULT_OPUS_MODEL', of('ANTHROPIC_DEFAULT_OPUS_MODEL')),
    await $.env.set('ANTHROPIC_DEFAULT_SONNET_MODEL', of('ANTHROPIC_DEFAULT_SONNET_MODEL')),
    await $.env.set('ANTHROPIC_DEFAULT_HAIKU_MODEL', of('ANTHROPIC_DEFAULT_HAIKU_MODEL')),
    await $.env.set('ANTHROPIC_DEFAULT_FABLE_MODEL', of('ANTHROPIC_DEFAULT_FABLE_MODEL')),
    await $.env.set('CLAUDE_CODE_ATTRIBUTION_HEADER', of('CLAUDE_CODE_ATTRIBUTION_HEADER')),
    await $.env.set('CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS', of('CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS')),
    await $.env.set('CLAUDE_CODE_AUTO_MODE_SERVER', of('CLAUDE_CODE_AUTO_MODE_SERVER')),
    await $.env.set('CLAUDE_CODE_DISABLE_1M_CONTEXT', of('CLAUDE_CODE_DISABLE_1M_CONTEXT')),
    await $.env.set('CLAUDE_CODE_BRIDGE_ROUTER', of('CLAUDE_CODE_BRIDGE_ROUTER')),
  ]

  if (!isWindowFixed) {
    results.push(await $.env.set('CLAUDE_CODE_MAX_CONTEXT_TOKENS', of('CLAUDE_CODE_MAX_CONTEXT_TOKENS')))
  }

  const refused = results.find(each => 'deny' in each)

  if (refused !== undefined && 'deny' in refused) {
    return String(refused.deny)
  }

  const last = await $.env.set('ANTHROPIC_BASE_URL', of('ANTHROPIC_BASE_URL'))

  return 'deny' in last ? String(last.deny) : undefined
}

/** True after a switch to a router: its model must not decide what auto mode lets through. */
const guard = { isOn: false }

async function switchTo($: EngineInterface, to: Provider): Promise<string> {
  if ((await read($, current)) === to) {
    return `Already on ${NAMES[to]}.`
  }

  const found = await variablesFor($, to)

  if (found.variables === undefined) {
    return `${found.error ?? `${NAMES[to]}: no settings.`} Nothing changed.`
  }

  const tier = await tierNow($)
  // A call that fails half way must say so too: the address is at nowhere then.
  const refused = await point($, found.variables).catch((error: unknown) => String(error))

  if (refused !== undefined) {
    await update($, current, () => 'broken')

    return `Switch stopped: ${refused}. No request leaves this session until you pick a provider again.`
  }

  await $.env.set('CLAUDE_CODE_BRIDGE_PROVIDER', to)
  await update($, current, () => to)
  guard.isOn = to === 'freellmapi' || to === 'omniroute'
  // The tier names the new provider's model. From a timer: "/model" cannot run inside the hook of "/provider".
  $.clock.after(1, () => void $.command.run({ command: 'model', args: tier }))

  const note = to === 'claude' ? ' Claude may refuse answers a router gave earlier: switch back if it does.' : ''

  return `The next message goes to ${NAMES[to]}.${note}`
}

async function takeWaiting($: EngineInterface): Promise<void> {
  const to = await read($, waiting)

  if (to !== null) {
    await update($, waiting, () => null)
    $.ui.toast(await switchTo($, to))
  }
}

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    const result = await next(e)
    const at = asProvider(await $.env.get('CLAUDE_CODE_BRIDGE_PROVIDER'))

    // Only sessions that run.bat started can switch.
    if (at !== undefined) {
      await keepOwn($, at)
      await update($, current, () => at)
      await $.command.register({
        name: 'provider',
        description: 'Move this session to Codex, Claude, FreeLLMAPI or OmniRoute',
        argumentHint: '[codex|claude|freellmapi|omniroute]',
      })
    }

    return result
  })

  on('command.run', { command: 'provider' }, async ($, e) => {
    const to = asProvider(e.args.trim().toLowerCase())

    if (to === undefined) {
      return { text: `On ${await read($, current)}. Type /provider and one of: ${PROVIDERS.join(', ')}.` }
    }

    return { text: await switchTo($, to) }
  })

  // A turn keeps its provider to the end.
  on('turn.complete', async ($, e, next) => {
    const result = await next(e)

    if (e.agentId === undefined) {
      await takeWaiting($)
    }

    return result
  })

  // After a switch to a router, a call that auto mode would send to the model for a verdict goes to the person.
  on('tool.check', async ($, e, next) => {
    const verdict = await next(e)

    if (!guard.isOn || verdict.decision !== 'ask') {
      return verdict
    }

    return { ...verdict, decision: 'ask', reason: 'This session moved to a router: you decide, not its model.' }
  })

  on('ui.render', { component: 'AbovePrompt' }, async ($, e, next) => {
    const at = await read($, current)

    // Terminal only, as the other rows.
    if (at === null || e.props.hasSurvey || e.surface !== 'terminal') {
      return next(e)
    }

    const { Box, Button, Text } = $.ui.resolve(e)
    const queued = await read($, waiting)
    const pick = async (to: Provider) => {
      if (e.props.isWorking) {
        await update($, waiting, () => (to === at ? null : to))

        return
      }

      $.ui.toast(await switchTo($, to))
    }

    return (
      <Box flexDirection="row" flexWrap="wrap" columnGap={1}>
        <Text dimColor>{'via'.padEnd(6)}</Text>
        {PROVIDERS.map(provider =>
          provider === at ? (
            <Button key={`via-${provider}`} label={provider} variant="primary" onPress={() => pick(provider)} />
          ) : (
            <Button key={`via-${provider}`} label={provider} plain dimColor onPress={() => pick(provider)} />
          ),
        )}
        {queued === null ? null : <Text dimColor>{`${queued} after this answer`}</Text>}
      </Box>
    )
  })
}
