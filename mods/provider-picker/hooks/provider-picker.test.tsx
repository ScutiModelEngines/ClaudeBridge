import { expect, mock, test } from 'claude-code/testing'
import type { TestBody } from 'claude-code/testing'

const BAND = {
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

const START = { cwd: '/project', surface: 'terminal', isInteractive: true } as const
/** A command as the person types it. */
const typed = ($: Parameters<TestBody>[0], command: string, args = '') => $.command.run({
  command, args, origin: { kind: 'composer' }, presentation: { isFullscreen: false, columns: 80 },
})
const provider = ($: Parameters<TestBody>[0], args: string) => typed($, 'provider', args)
const NOWHERE = 'http://127.0.0.1:9'

const ROUTER = {
  ANTHROPIC_BASE_URL: 'http://router',
  ANTHROPIC_AUTH_TOKEN: 'router-key',
  ANTHROPIC_DEFAULT_SONNET_MODEL: 'auto/coding',
  CLAUDE_CODE_BRIDGE_ROUTER: 'OmniRoute',
  CLAUDE_CODE_MAX_CONTEXT_TOKENS: '128000',
}

/** The engine beneath the mod: an environment, the switch script and the commands it runs. */
function engine(on: Parameters<TestBody>[1], start: Record<string, string>) {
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

const CLAUDE = { CLAUDE_CODE_BRIDGE_PROVIDER: 'claude', CLAUDE_CODE_BRIDGE_HOME: 'C:\\bridge', ANTHROPIC_API_KEY: 'own' }

test('a session from elsewhere draws no row', async ($, on) => {
  engine(on, {})
  await $.session.start(START)
  const ui = await $.ui.mount({ ...BAND, surface: 'terminal' })

  expect(await ui.find({ key: 'via-codex' })).toBeUndefined()
  await ui.unmount()
})

test('the host scrolls the normal tree until only one row is available, and surveys take over', async ($, on) => {
  engine(on, CLAUDE)
  await $.session.start(START)
  const scrollable = await $.ui.mount({
    ...BAND, surface: 'terminal', props: { ...BAND.props, maxRows: 2, scroll: { offset: 0, bodyRows: 1 } },
  })
  await scrollable.press({ key: 'provider' })
  expect(await scrollable.find({ key: 'via-omniroute' })).toBeDefined()
  await scrollable.unmount()

  const summary = await $.ui.mount({
    ...BAND, surface: 'terminal', props: { ...BAND.props, maxRows: 1, scroll: { offset: 0, bodyRows: 0 } },
  })
  expect(await summary.find({ type: 'Text', text: /Claude.*Ctx --/ })).toBeDefined()
  expect(await summary.find({ type: 'Button' })).toBeUndefined()
  await summary.unmount()

  const survey = await $.ui.mount({ ...BAND, surface: 'terminal', props: { ...BAND.props, hasSurvey: true } })
  expect(await survey.find({ type: 'Text', text: 'engine' })).toBeDefined()
  expect(await survey.find({ type: 'Button' })).toBeUndefined()
  await survey.unmount()
})

test('a switch sets the address last, keeps the tier and unsets the own key', async ($, on) => {
  const { env, script, sets, commands, clock } = engine(on, CLAUDE)
  await $.session.start(START)
  const { text } = await provider($, 'omniroute')

  expect(text).toBe('The next message goes to OmniRoute.')
  expect(script.runs).toEqual(['omniroute'])
  expect(sets[0]).toBe(`base=${NOWHERE}`)
  expect(sets.indexOf('ANTHROPIC_AUTH_TOKEN') < sets.indexOf('base=http://router')).toBe(true)
  expect(env['ANTHROPIC_API_KEY']).toBeUndefined()
  expect(env['CLAUDE_CODE_MAX_CONTEXT_TOKENS']).toBe('128000')
  expect(env['CLAUDE_CODE_BRIDGE_PROVIDER']).toBe('omniroute')
  await clock.advance(5)
  expect(commands).toContain('model opus')
})

test('a switch keeps the picked tier when two tiers share its model', async ($, on) => {
  const shared = 'claude-opus-5-5'
  const { commands, clock } = engine(on, {
    ...CLAUDE, ANTHROPIC_DEFAULT_OPUS_MODEL: shared, ANTHROPIC_DEFAULT_FABLE_MODEL: shared,
  })
  await $.session.start(START)
  await typed($, 'model', 'fable')
  commands.length = 0
  await provider($, 'omniroute')
  await clock.advance(5)

  expect(commands).toContain('model fable')
})

test('back on Claude the router key goes before the address and the own key returns', async ($, on) => {
  const { env, sets } = engine(on, CLAUDE)
  await $.session.start(START)
  await provider($, 'omniroute')
  sets.length = 0
  const { text } = await provider($, 'claude')

  expect(text).toMatch(/goes to Claude/)
  expect(sets[0]).toBe(`base=${NOWHERE}`)
  expect(sets[sets.length - 2]).toBe('base=')
  expect(env['ANTHROPIC_AUTH_TOKEN']).toBeUndefined()
  expect(env['ANTHROPIC_BASE_URL']).toBeUndefined()
  expect(env['CLAUDE_CODE_BRIDGE_ROUTER']).toBeUndefined()
  expect(env['ANTHROPIC_API_KEY']).toBe('own')
})

test('the Anthropic API key of the session does not follow it to Claude', async ($, on) => {
  const { env } = engine(on, {
    CLAUDE_CODE_BRIDGE_PROVIDER: 'anthropic', CLAUDE_CODE_BRIDGE_HOME: 'C:\\bridge', ANTHROPIC_API_KEY: 'provider-key',
  })
  await $.session.start(START)
  const { text } = await provider($, 'claude')

  expect(text).toBe('The next message goes to Claude.')
  expect(env['ANTHROPIC_API_KEY']).toBeUndefined()
})

test('a context window set by the person stays', async ($, on) => {
  const { env } = engine(on, { ...CLAUDE, CLAUDE_CODE_BRIDGE_FIXED_WINDOW: '1', CLAUDE_CODE_MAX_CONTEXT_TOKENS: '5' })
  await $.session.start(START)
  await provider($, 'omniroute')

  expect(env['CLAUDE_CODE_MAX_CONTEXT_TOKENS']).toBe('5')
})

test('a provider that is not set up changes nothing', async ($, on) => {
  const { script, sets, commands } = engine(on, CLAUDE)
  script.answer = JSON.stringify({ error: 'OmniRoute: not set up.' })
  await $.session.start(START)
  const { text } = await provider($, 'omniroute')

  expect(text).toBe('OmniRoute: not set up. Nothing changed.')
  expect(sets).toEqual([])
  expect(commands.filter(each => each.startsWith('model'))).toEqual([])
})

test('a refused variable leaves the address at nowhere', async ($, on) => {
  const { env, refused } = engine(on, CLAUDE)
  await $.session.start(START)
  refused.name = 'ANTHROPIC_AUTH_TOKEN'
  const { text } = await provider($, 'omniroute')

  expect(text).toMatch(/Switch stopped/)
  expect(env['ANTHROPIC_BASE_URL']).toBe(NOWHERE)
  const ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect((await ui.find({ key: 'model' }))?.props.label).toBe('model unknown')
  await ui.unmount()
})

test('a press during a turn waits for its end', async ($, on) => {
  const { env, script } = engine(on, CLAUDE)
  on('turn.complete', () => ({ text: '' }))
  await $.session.start(START)
  const ui = await $.ui.mount({ ...BAND, props: { ...BAND.props, isWorking: true }, surface: 'terminal' })
  await ui.press({ key: 'provider' })
  await ui.press({ key: 'via-omniroute' })

  expect(script.runs).toEqual([])
  expect(await ui.find({ type: 'Text', text: 'Next: OmniRoute after answer' })).toBeDefined()

  await $.turn.complete({ turnId: 't1', reason: 'answer', answer: 'done', durationMs: 1, isAborted: false })

  expect(env['CLAUDE_CODE_BRIDGE_PROVIDER']).toBe('omniroute')
  await ui.unmount()
})

test('on a router the person decides what auto mode would ask a model', async ($, on) => {
  engine(on, CLAUDE)
  await $.session.start(START)

  expect((await $.tool.check({ tool: 'Bash', input: { command: 'ls' } })).reason).toBe('mode')

  await provider($, 'omniroute')

  expect((await $.tool.check({ tool: 'Bash', input: { command: 'ls' } })).reason).toMatch(/you decide/)

  await provider($, 'claude')

  expect((await $.tool.check({ tool: 'Bash', input: { command: 'ls' } })).reason).toBe('mode')
})

test('/bridge runs the script that opens another session', async ($, on) => {
  const { script } = engine(on, CLAUDE)
  await $.session.start(START)
  const { text } = await typed($, 'bridge')

  expect(script.runs).toEqual(['C:\\bridge\\tools\\new-session.ps1'])
  expect(text).toMatch(/new bridge session is opening/)
})

test('/bridge says when no session could be opened', async ($, on) => {
  const { script } = engine(on, CLAUDE)
  script.exitCode = 1
  await $.session.start(START)
  const { text } = await typed($, 'bridge')

  expect(text).toMatch(/Start cli\.bat by hand/)
})
