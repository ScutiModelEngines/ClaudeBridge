import { expect, test } from 'claude-code/testing'
import type { TestBody } from 'claude-code/testing'
import { BAND } from './testing'

const USAGE = {
  input_tokens: 1,
  output_tokens: 1,
  cache_read_input_tokens: 0,
  cache_creation_input_tokens: 0,
}

/** A gateway's models, as the bridge sets them. */
const ENV: Record<string, string> = {
  ANTHROPIC_DEFAULT_OPUS_MODEL: 'gpt-o',
  ANTHROPIC_DEFAULT_SONNET_MODEL: 'gpt-s',
  ANTHROPIC_DEFAULT_HAIKU_MODEL: 'gpt-h',
  ANTHROPIC_DEFAULT_FABLE_MODEL: 'gpt-f',
}

/** The engine beneath the mod: a session whose model and effort the two commands change. */
function engine(on: Parameters<TestBody>[1], answer: string | null = 'opus', env = ENV, bridge: object = { own: true }) {
  const session = { model: 'gpt-s', effort: 'high' }
  const sent: { model: string; effort: unknown }[] = []
  const routed: string[] = []
  const commands: string[] = []

  on('env.get', (_, e) => ({ value: e.name === 'CLAUDE_CODE_BRIDGE_PROVIDER' ? 'claude' : env[e.name] }))
  on('command.register', (_, e) => ({ value: { command: e.name } }))
  on('session.usage', () => ({ value: { startedAt: 0, context: { window: 200_000 }, rateLimits: [] } }))
  on('session.model', () => ({ value: session.model }))
  on('settings.read', () => ({ value: { effortLevel: 'medium' } }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('command.run', (_, e) => {
    commands.push(`${e.command} ${e.args}`.trim())

    if (e.args === '') {
      return { text: 'Cancelled' }
    }

    if (e.command === 'effort') {
      session.effort = e.args

      return { text: `Set effort level to ${e.args} (this session only)` }
    }

    session.model = env[`ANTHROPIC_DEFAULT_${e.args.toUpperCase()}_MODEL`] ?? e.args

    return { text: `Set model to ${session.model}` }
  })
  on('http.fetch', () => ({ value: { status: 200, ok: true, headers: {}, text: JSON.stringify(bridge) } }))
  on('turn.start', (_, e) => ({ turnId: e.turnId }))
  on('turn.step', async function* (_, e) {
    sent.push({ model: e.model, effort: e.effort })

    return {
      turnId: e.turnId,
      index: e.index,
      answer: '',
      toolUses: [],
      stopReason: 'end_turn',
      usage: null,
    }
  })
  on('model.complete', (_, e) => {
    routed.push(e.model)

    return {
      value:
        answer === null
          ? { isAnswered: false, reason: 'aborted', usage: USAGE }
          : { isAnswered: true, text: answer, usage: USAGE },
    }
  })

  return { session, sent, routed, commands }
}

type Session = ReturnType<typeof engine>['session']

async function turn($: Parameters<TestBody>[0], session: Session, turnId: string, text: string, agentId?: string) {
  await $.turn.start({ turnId, text, agentId })
  const request = { turnId, index: 0, model: session.model, effort: session.effort as 'high', messageCount: 1, agentId }

  for await (const _ of $.turn.step(request)) {
    // The test engine streams nothing.
  }
}

/** A command as the person types it. */
function typed($: Parameters<TestBody>[0], command: string, args = '') {
  const presentation = { isFullscreen: false, columns: 80 }

  return $.command.run({ command, args, origin: { kind: 'composer' }, presentation })
}

async function mountBand($: Parameters<TestBody>[0]) {
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  return $.ui.mount({ ...BAND, surface: 'terminal' })
}

type Band = Awaited<ReturnType<typeof mountBand>>
const label = async (ui: Band, key: string) => (await ui.find({ key }))?.props.label

test('the rows start on the session model and the saved effort', async ($, on) => {
  engine(on)
  const ui = await mountBand($)

  expect(await label(ui, 'model')).toBe('Standard · gpt-s')
  expect(await label(ui, 'effort')).toBe('Effort medium')
  await ui.unmount()
})

test('a press runs the real command and the rows follow', async ($, on) => {
  const { session, sent, commands } = engine(on)
  const ui = await mountBand($)

  await ui.press({ key: 'model' })
  await ui.press({ key: 'model-haiku' })
  await ui.press({ key: 'effort' })
  await ui.press({ key: 'effort-max' })

  expect(commands).toEqual(['model haiku', 'effort max'])
  expect(session).toEqual({ model: 'gpt-h', effort: 'max' })
  expect(await label(ui, 'model')).toBe('Light · gpt-h')
  expect(await label(ui, 'effort')).toBe('Effort max')

  await turn($, session, 't1', 'hello')
  expect(sent).toEqual([{ model: 'gpt-h', effort: 'max' }])
  await ui.unmount()
})

test('a typed command moves the rows, a cancelled one does not', async ($, on) => {
  engine(on)
  const ui = await mountBand($)

  await typed($, 'effort', 'low')
  await typed($, 'model', 'fable')
  await typed($, 'effort')
  await ui.press({ key: 'model' })
  await ui.press({ key: 'model-auto' })
  await typed($, 'model')
  expect(await label(ui, 'model')).toMatch(/^Auto/)
  expect(await label(ui, 'effort')).toBe('Effort low')

  await typed($, 'model', 'opus')
  expect(await label(ui, 'model')).toBe('Heavy · gpt-o')
  expect(await label(ui, 'effort')).toBe('Effort low')
  await ui.unmount()
})

test('the row names the tiers and the model of each, and follows a change of provider', async ($, on) => {
  const env: Record<string, string> = { ...ENV }
  engine(on, null, env)
  const ui = await mountBand($)
  await ui.press({ key: 'model' })
  const labels = async () => {
    const found = await Promise.all(['haiku', 'sonnet', 'opus', 'fable'].map(each => ui.find({ key: `model-${each}` })))

    return found.map(button => button?.props.label)
  }

  expect(await labels()).toEqual(['Light', '* Standard', 'Heavy', 'Extreme'])

  // The provider mod changes the variables, then runs "/model".
  env['ANTHROPIC_DEFAULT_HAIKU_MODEL'] = 'openrouter/vendor/a-very-long-model-name:free'
  delete env['ANTHROPIC_DEFAULT_FABLE_MODEL']
  await typed($, 'model', 'sonnet')

  expect(await labels()).toEqual(['Light', '* Standard', 'Heavy', 'Extreme'])
  expect(await ui.find({ type: 'Text', text: env['ANTHROPIC_DEFAULT_HAIKU_MODEL'] })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: 'fable' })).toBeDefined()
  await ui.press({ key: 'close' })
  expect(await ui.find({ key: 'model-haiku' })).toBeUndefined()
  await ui.unmount()
})

test('tiers that share a model keep the one asked for', async ($, on) => {
  const { session } = engine(on, null, { ...ENV, ANTHROPIC_DEFAULT_OPUS_MODEL: 'vendor/sonnet-family',
    ANTHROPIC_DEFAULT_FABLE_MODEL: 'vendor/sonnet-family' })
  const ui = await mountBand($)

  await ui.press({ key: 'model' })
  await ui.press({ key: 'model-fable' })
  await turn($, session, 't1', 'hello')
  expect(await label(ui, 'model')).toMatch(/^Extreme · /)

  await ui.press({ key: 'model' })
  await ui.press({ key: 'model-opus' })
  expect(await label(ui, 'model')).toMatch(/^Heavy · /)

  await typed($, 'model', 'fable')
  expect(await label(ui, 'model')).toMatch(/^Extreme · /)
  await ui.unmount()
})

test('router origin follows the new transcript after clear and survives resume', async ($, on) => {
  engine(on, null, { ...ENV, CLAUDE_CODE_BRIDGE_ROUTER: 'DeepSeek API' })
  const origins: Record<string, string> = {}
  on('fs.write', (_, e) => {
    origins[e.path.replace(/\\/g, '/').replace(/^[a-z]:/i, '')] = e.text
    return { value: undefined }
  })
  on('classic.SessionStart', () => ({}))

  await $.classic.SessionStart({ source: 'startup', transcript_path: '/project/first.jsonl' })
  await $.classic.SessionStart({ source: 'resume', transcript_path: '/project/another.jsonl' })
  await $.classic.SessionStart({ source: 'clear', transcript_path: '/project/cleared.jsonl' })

  expect(origins).toEqual({
    '/project/first/ccb-providers/origin': 'DeepSeek API',
    '/project/cleared/ccb-providers/origin': 'DeepSeek API',
  })
})

test('auto asks haiku once per prompt, keeps the session model and shows its pick', async ($, on) => {
  const { session, sent, routed, commands } = engine(on, 'Opus.')
  const ui = await mountBand($)

  await ui.press({ key: 'model' })
  await ui.press({ key: 'model-auto' })
  await turn($, session, 't1', 'redesign the storage layer')
  await turn($, session, 't2', '')

  expect(routed).toEqual(['haiku'])
  expect(sent.map(request => request.model)).toEqual(['opus', 'opus'])
  expect(commands).toEqual([])
  expect(await label(ui, 'model')).toBe('Auto · last Heavy: gpt-o')

  await ui.press({ key: 'model' })
  await ui.press({ key: 'model-auto' })
  await turn($, session, 't3', 'hello')
  expect(sent[2]?.model).toBe('gpt-s')
  await ui.unmount()
})

for (const answer of [null, 'no idea']) {
  test(`auto falls back to sonnet when the router says ${answer}`, async ($, on) => {
    const { session, sent } = engine(on, answer)
    const ui = await mountBand($)

    await ui.press({ key: 'model' })
    await ui.press({ key: 'model-auto' })
    await turn($, session, 't1', 'hello')

    expect(sent[0]?.model).toBe('sonnet')
    await ui.unmount()
  })
}

for (const [tier, model] of [['haiku', 'haiku'], [null, 'sonnet']] as const) {
  test(`auto takes ${tier} from the model of Settings and leaves the light tier alone`, async ($, on) => {
    const { session, sent, routed } = engine(on, 'opus', { ...ENV }, { tier })
    const ui = await mountBand($)

    await ui.press({ key: 'model' })
    await ui.press({ key: 'model-auto' })
    await turn($, session, 't1', 'hello')

    expect(sent[0]?.model).toBe(model)
    expect(routed).toEqual([])
    await ui.unmount()
  })
}

test('a subagent keeps its own model', async ($, on) => {
  const { session, sent, routed } = engine(on)
  const ui = await mountBand($)

  await ui.press({ key: 'model' })
  await ui.press({ key: 'model-auto' })
  await turn($, session, 't1', 'search the code', 'agent-1')

  expect(sent[0]?.model).toBe('gpt-s')
  expect(routed).toEqual([])
  await ui.unmount()
})

test('the desktop app and the editors get no rows', async ($, on) => {
  engine(on)
  on('ui.render', ($, e) => {
    const { Text } = $.ui.resolve(e)

    return <Text>engine</Text>
  })

  for (const surface of ['desktop', 'vscode', 'mobile'] as const) {
    const ui = await $.ui.mount({ ...BAND, surface })

    expect(await ui.find({ type: 'Button' })).toBeUndefined()
    await ui.unmount()
  }
})
