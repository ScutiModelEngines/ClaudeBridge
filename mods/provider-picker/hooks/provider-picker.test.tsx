import { expect, test } from 'claude-code/testing'
import { BAND, CLAUDE, engine, NOWHERE, provider, START, typed } from './testing'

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

test('a switch to FreeModels applies at once and loads bridge state in the background', async ($, on) => {
  const { env, script, commands, clock } = engine(on, CLAUDE)
  await $.session.start(START)
  const { text } = await provider($, 'freemodels')

  expect(text).toBe('The next message goes to FreeRouter.')
  expect(env['ANTHROPIC_BASE_URL']).toBe('http://127.0.0.1:29654/freemodels')
  expect(env['ANTHROPIC_AUTH_TOKEN']).toBe('local')
  expect(env['ANTHROPIC_DEFAULT_OPUS_MODEL']).toBe('freemodels-heavy')
  expect(env['ANTHROPIC_DEFAULT_SONNET_MODEL']).toBe('freemodels-standard')
  expect(env['ANTHROPIC_DEFAULT_HAIKU_MODEL']).toBe('freemodels-light')
  expect(env['ANTHROPIC_DEFAULT_FABLE_MODEL']).toBe('freemodels-extreme')
  expect(env['ANTHROPIC_API_KEY']).toBeUndefined()
  expect(env['CLAUDE_CODE_BRIDGE_ROUTER']).toBe('FreeModels')
  expect(env['CLAUDE_CODE_BRIDGE_PROVIDER']).toBe('freemodels')

  await new Promise(resolve => setTimeout(resolve, 0))
  expect(script.runs).toEqual(['opus'])
  await clock.advance(5)
  expect(commands).toContain('model opus')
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
  await ui.press({ key: 'via-codex' })

  expect(script.runs).toEqual([])
  expect(await ui.find({ type: 'Text', text: 'Next: Codex after answer' })).toBeDefined()

  await $.turn.complete({ turnId: 't1', reason: 'answer', answer: 'done', durationMs: 1, isAborted: false })

  expect(env['CLAUDE_CODE_BRIDGE_PROVIDER']).toBe('codex')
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

test('FreeModels model picker loads named choices directly and shows every row', async ($, on) => {
  const { script } = engine(on, {
    CLAUDE_CODE_BRIDGE_PROVIDER: 'freemodels', CLAUDE_CODE_BRIDGE_HOME: 'C:\\bridge',
    ANTHROPIC_BASE_URL: 'http://127.0.0.1:29654/freemodels',
  })
  const choices = [
    { id: 'freemodels-light', label: 'Light', available: true },
    { id: 'freemodels-standard', label: 'Standard', available: true },
    { id: 'freemodels-heavy', label: 'Heavy', available: true },
    { id: 'freemodels-extreme', label: 'Extreme', available: true },
    { id: 'freemodels-deepseek-v4-1-flash-1214', label: 'DeepSeek Flash V4.1 1214', available: false },
    { id: 'freemodels-gemini-4-neon', label: 'Gemini Neon', available: true },
    { id: 'freemodels-gpt-6-3-astra', label: 'GPT-6.3 Astra', available: true },
  ]
  const asked: string[] = []
  on('http.fetch', (_, e) => {
    asked.push(e.url)

    return { value: { status: 200, ok: true, headers: {}, text: JSON.stringify({ models: choices }) } }
  })
  await $.session.start(START)
  const ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  await ui.press({ key: 'model' })

  expect(asked).toEqual(['http://127.0.0.1:29654/web/api/freemodels/choices'])
  expect(script.runs).toEqual([])
  expect((await ui.find({ key: 'freemodels-gemini-4-neon' }))?.props.label).toBe('Gemini Neon')
  expect((await ui.find({ key: 'freemodels-gpt-6-3-astra' }))?.props.label).toBe('GPT-6.3 Astra')
  expect(await ui.find({ type: 'Text', text: 'DeepSeek Flash V4.1 1214 (Unavailable)' })).toBeDefined()
  await ui.unmount()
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
