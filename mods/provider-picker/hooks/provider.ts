import { atom, read, update } from 'claude-code'
import type { EngineInterface, Register } from 'claude-code'

import type { Provider } from '../types'
import { tierOf } from './model'

const current = atom({ plugin: 'provider-picker', key: 'current' } as const, null)
const waiting = atom({ plugin: 'provider-picker', key: 'waiting' } as const, null)

export const PROVIDERS: readonly Provider[] = [
  'freemodels', 'codex', 'claude', 'minimax', 'deepseek', 'openai', 'anthropic',
]
export const PROVIDER_NAMES: Record<Provider, string> = {
  codex: 'Codex',
  claude: 'Claude',
  freellmapi: 'FreeLLMAPI',
  omniroute: 'OmniRoute',
  freemodels: 'FreeRouter',
  minimax: 'MiniMax API',
  deepseek: 'DeepSeek API',
  openai: 'OpenAI API',
  anthropic: 'Anthropic API',
}

/** The providers that auto mode must not decide for. */
const GUARD_PROVIDERS: readonly Provider[] = ['freellmapi', 'omniroute', 'freemodels', 'minimax', 'deepseek']

/**
 * Nothing listens here. The address points at it while the other variables change, so no request can take one
 * provider's key or login to another.
 */
const NOWHERE = 'http://127.0.0.1:9'

/** The variables of a provider; a missing or null one is unset. */
type Variables = Record<string, string | null | undefined>

// Direct router IDs remain valid for existing sessions and explicit commands.
const asProvider = (value: unknown): Provider | undefined =>
  (Object.keys(PROVIDER_NAMES) as Provider[]).find(each => each === value)

/** What the Claude choice runs with: the person's own address, token and key, as the session had them. */
const own: { isKept: boolean; base?: string; token?: string; key?: string } = { isKept: false }

async function keepOwn($: EngineInterface, at: string): Promise<void> {
  if (own.isKept) {
    return
  }

  own.isKept = true
  // A session that started on Codex or a router had its address and token set by the launcher. One that started on
  // the Anthropic API has the provider's key here: it is not the person's own, and Claude must not be billed to it.
  own.key = at === 'anthropic' ? undefined : await $.env.get('ANTHROPIC_API_KEY')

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
  const argv = ['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', `${folder}\\tools\\switch-provider.ps1`, to]

  try {
    // The script checks the router, or starts the bridge, which can take a while.
    const run = await $.process.run(argv, { timeoutMs: 100_000 })
    const answer = JSON.parse(run.stdout.trim().split('\n').pop() ?? '') as { variables?: Variables; error?: string }

    return answer
  } catch {
    // The reason is left out: the script's output can hold a key.
    return { error: `${PROVIDER_NAMES[to]}: the switch script gave no answer.` }
  }
}

/** The FreeRouter relay is local and fixed, so switching does not wait for bridge state or catalog discovery. */
async function freeModelsVariables($: EngineInterface): Promise<Variables> {
  // Mirrors the FreeRouter branch of tools/provider-env.ps1.
  const port = (await $.env.get('BRIDGE_PORT')) || '29654'

  return {
    ANTHROPIC_BASE_URL: `http://127.0.0.1:${port}/freemodels`,
    ANTHROPIC_AUTH_TOKEN: 'local',
    ANTHROPIC_DEFAULT_OPUS_MODEL: 'freemodels-heavy',
    ANTHROPIC_DEFAULT_SONNET_MODEL: 'freemodels-standard',
    ANTHROPIC_DEFAULT_HAIKU_MODEL: 'freemodels-light',
    ANTHROPIC_DEFAULT_FABLE_MODEL: 'freemodels-extreme',
    CLAUDE_CODE_ATTRIBUTION_HEADER: '0',
    CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS: '1',
    CLAUDE_CODE_AUTO_MODE_SERVER: '0',
    CLAUDE_CODE_DISABLE_1M_CONTEXT: '1',
    CLAUDE_CODE_BRIDGE_ROUTER: 'FreeModels', // FreeRouter's name in conversation records
    ANTHROPIC_API_KEY: null,
    CLAUDE_CODE_MAX_CONTEXT_TOKENS: '128000',
  }
}

/** Starts the bridge if needed and fills its choices cache without holding up the switch. */
async function warmFreeModels($: EngineInterface, tier: string): Promise<void> {
  try {
    const folder = await $.env.get('CLAUDE_CODE_BRIDGE_HOME')

    if (folder) {
      await $.process.run(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File',
        `${folder}\\tools\\switch-provider.ps1`, 'freemodels', '-Tier', tier], { timeoutMs: 100_000 })
    }
  } catch {
    // The picker retries on open and requests report their own errors.
  }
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
  const from = await read($, current)

  if (from === to) {
    return `Already on ${PROVIDER_NAMES[to]}.`
  }

  // The tier of the model in force, so the switch keeps it: with a shared model, the one picked last. Sonnet when
  // it is not known.
  const picked = (await read($, { plugin: 'provider-picker', key: 'tier' })) ?? null
  const tier = (await tierOf($, await $.session.model(), picked)) ?? 'sonnet'
  const found = to === 'freemodels'
    ? { variables: await freeModelsVariables($) }
    : await variablesFor($, to)

  if (found.variables === undefined) {
    return `${found.error ?? `${PROVIDER_NAMES[to]}: no settings.`} Nothing changed.`
  }

  // A call that fails half way must say so too: the address is at nowhere then.
  const refused = await point($, found.variables).catch((error: unknown) => String(error))

  if (refused !== undefined) {
    await update($, current, () => 'broken')

    return `Switch stopped: ${refused}. No request leaves this session until you pick a provider again.`
  }

  await $.env.set('CLAUDE_CODE_BRIDGE_PROVIDER', to)
  await update($, current, () => to)
  guard.isOn = GUARD_PROVIDERS.includes(to)
  if (to === 'freemodels') {
    void warmFreeModels($, tier)
  }
  // The tier names the new provider's model. From a timer: "/model" cannot run inside the hook of "/provider".
  $.clock.after(1, () => void $.command.run({ command: 'model', args: tier }))

  // Claude and the Anthropic API serve the same models: only answers from elsewhere can be refused.
  const isClaude = (provider: typeof from) => provider === 'claude' || provider === 'anthropic'
  const note = isClaude(to) && !isClaude(from)
    ? ' Claude may refuse answers a router gave earlier: switch back if it does.' : ''

  return `The next message goes to ${PROVIDER_NAMES[to]}.${note}`
}

export async function pickProvider($: EngineInterface, to: Provider, isWorking: boolean): Promise<void> {
  if (isWorking) {
    const at = await read($, current)
    await update($, waiting, () => to === at ? null : to)
    return
  }

  $.ui.toast(await switchTo($, to))
}

export async function takeWaiting($: EngineInterface): Promise<void> {
  const to = await read($, waiting)

  if (to !== null) {
    await update($, waiting, () => null)
    $.ui.toast(await switchTo($, to))
  }
}

export async function startProvider($: EngineInterface): Promise<void> {
  const at = asProvider(await $.env.get('CLAUDE_CODE_BRIDGE_PROVIDER'))

  // Only sessions that cli.bat started can switch.
  if (at === undefined) return

  await keepOwn($, at)
  await update($, current, () => at)
  await $.command.register({
    name: 'provider',
    description: 'Move this session to FreeRouter, Codex, Claude or an API key provider',
    argumentHint: `[${PROVIDERS.join('|')}]`,
  })
}

export const registerProvider: Register = on => {
  on('command.run', { command: 'provider' }, async ($, e) => {
    const to = asProvider(e.args.trim().toLowerCase())

    if (to === undefined) {
      return { text: `On ${await read($, current)}. Type /provider and one of: ${PROVIDERS.join(', ')}.` }
    }

    return { text: await switchTo($, to) }
  })

  // After a switch to a router, a call that auto mode would send to the model for a verdict goes to the person.
  on('tool.check', async ($, e, next) => {
    const verdict = await next(e)

    if (!guard.isOn || verdict.decision !== 'ask') {
      return verdict
    }

    return { ...verdict, decision: 'ask', reason: 'This session moved to a router: you decide, not its model.' }
  })
}
