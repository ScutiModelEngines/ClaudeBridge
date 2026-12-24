import { mock } from 'claude-code/testing'
import type { TestBody } from 'claude-code/testing'

export const BAND = {
  plugin: 'provider-picker',
  component: 'AbovePrompt',
  props: {
    hasSurvey: false,
    isCollapsed: false,
    isWorking: false,
    maxRows: 10,
    bodyColumns: 80,
    scroll: { offset: 0, bodyRows: 9 },
    view: {},
  },
} as const

export const START = { cwd: '/project', surface: 'terminal', isInteractive: true } as const
/** A command as the person types it. */
export const typed = ($: Parameters<TestBody>[0], command: string, args = '') => $.command.run({
  command, args, origin: { kind: 'composer' }, presentation: { isFullscreen: false, columns: 80 },
})
export const provider = ($: Parameters<TestBody>[0], args: string) => typed($, 'provider', args)
export const NOWHERE = 'http://127.0.0.1:9'

const ROUTER = {
  ANTHROPIC_BASE_URL: 'http://router',
  ANTHROPIC_AUTH_TOKEN: 'router-key',
  ANTHROPIC_DEFAULT_SONNET_MODEL: 'auto/coding',
  CLAUDE_CODE_BRIDGE_ROUTER: 'DeepSeek API',
  CLAUDE_CODE_MAX_CONTEXT_TOKENS: '128000',
}

/** The engine beneath the mod: an environment, the switch script and the commands it runs. */
export function engine(on: Parameters<TestBody>[1], start: Record<string, string>) {
  const env: Record<string, string | undefined> = { ...start }
  const script = { answer: JSON.stringify({ variables: ROUTER }), exitCode: 0, runs: [] as string[] }
  const sets: string[] = []
  const commands: string[] = []
  const refused = { name: '' }
  const clock = mock.clock(on, { now: 0 })

  on('env.get', (_, e) => ({ value: env[e.name] }))
  on('env.set', (_, e) => {
    if (e.name === refused.name) {
      return { value: { deny: 'launch only' } }
    }

    env[e.name] = e.value
    sets.push(e.name === 'ANTHROPIC_BASE_URL' ? `base=${e.value ?? ''}` : e.name)

    return { value: {} }
  })
  on('process.run', (_, e) => {
    script.runs.push(e.argv[e.argv.length - 1] ?? '')

    return {
      value: { exitCode: script.exitCode, stdout: script.answer, stderr: '', isStdoutTruncated: false, isStderrTruncated: false },
    }
  })
  on('session.model', () => ({ value: 'claude-opus-5-5' }))
  on('session.usage', () => ({ value: { startedAt: 0, context: { window: 200_000 }, rateLimits: [] } }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('settings.read', () => ({ value: {} }))
  on('command.register', (_, e) => ({ value: { command: e.name } }))
  on('command.run', (_, e) => {
    commands.push(`${e.command} ${e.args}`.trim())

    return { text: '' }
  })
  on('tool.check', () => ({ decision: 'ask' as const, reason: 'mode' }))
  on('ui.render', ($, e) => {
    const { Text } = $.ui.resolve(e)

    return <Text>engine</Text>
  })

  return { env, script, sets, commands, refused, clock }
}

export const CLAUDE = { CLAUDE_CODE_BRIDGE_PROVIDER: 'claude', CLAUDE_CODE_BRIDGE_HOME: 'C:\\bridge', ANTHROPIC_API_KEY: 'own' }
