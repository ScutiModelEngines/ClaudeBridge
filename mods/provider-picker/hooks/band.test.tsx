import { expect, test } from 'claude-code/testing'
import { BAND, CLAUDE, engine, provider, START } from './testing'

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
  expect(await scrollable.find({ key: 'via-freemodels' })).toBeDefined()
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

test('while FreeModels works, the band names the source and model answering this session', async ($, on) => {
  const { clock } = engine(on, {
    CLAUDE_CODE_BRIDGE_PROVIDER: 'freemodels', CLAUDE_CODE_BRIDGE_HOME: 'C:\\bridge',
    ANTHROPIC_BASE_URL: 'http://127.0.0.1:29654/freemodels',
  })
  const asked: string[] = []
  on('session.info', () => ({ value: { transcriptPath: 'C:\\claude\\projects\\x\\abc-123.jsonl' } }))
  on('http.fetch', (_, e) => {
    asked.push(e.url)
    const route = e.url.includes('/freemodels/route') ? { source: 'OmniRoute', model: 'prov/model-x:free' } : null

    return { value: { status: 200, ok: true, headers: {}, text: JSON.stringify({ route }) } }
  })
  await $.session.start(START)
  await clock.advance(2_000)

  expect(asked).toContain('http://127.0.0.1:29654/freemodels/route?session=abc-123')
  const idle = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect(await idle.find({ type: 'Text', text: 'via OmniRoute · prov/model-x:free' })).toBeUndefined()
  await idle.unmount()
  const working = await $.ui.mount({ ...BAND, props: { ...BAND.props, isWorking: true }, surface: 'terminal' })
  expect(await working.find({ type: 'Text', text: 'via OmniRoute · prov/model-x:free' })).toBeDefined()
  await working.unmount()
})

test('when a FreeModels turn ends, the band lists every source and model that answered it', async ($, on) => {
  engine(on, {
    CLAUDE_CODE_BRIDGE_PROVIDER: 'freemodels', CLAUDE_CODE_BRIDGE_HOME: 'C:\\bridge',
    ANTHROPIC_BASE_URL: 'http://127.0.0.1:29654/freemodels',
  })
  on('session.info', () => ({ value: { transcriptPath: 'C:\\claude\\projects\\x\\abc-123.jsonl' } }))
  on('turn.start', (_, e) => ({ turnId: e.turnId }))
  on('turn.complete', () => ({ text: '' }))
  on('http.fetch', () => ({ value: { status: 200, ok: true, headers: {}, text: JSON.stringify({ route: null, answered: [
    { source: 'OmniRoute', model: 'old/model', at: -5 }, // answered an earlier turn
    { source: 'OmniRoute', model: 'a/one', at: 1, tokens_per_s: 40, input_tokens: 1_000, output_tokens: 20 },
    { source: 'FreeLLMAPI', model: 'b/two', at: 2, tokens_per_s: null }, // the bridge could not time it
    { source: 'OmniRoute', model: 'a/one', at: 3, tokens_per_s: 60, input_tokens: 2_000, output_tokens: 30 },
  ] }) } }))
  await $.session.start(START)
  await $.turn.start({ turnId: 't1', text: 'hi' } as never)
  await $.turn.complete({ turnId: 't1', reason: 'answer', answer: 'done', durationMs: 1, isAborted: false })

  const ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect(await ui.find({ type: 'Text', text: 'Answered by OmniRoute · a/one 50 tok/s (min 40, max 60) 3.0k in, 50 out; FreeLLMAPI · b/two' })).toBeDefined()
  await ui.unmount()
})

test('every provider shows the answering model and its tokens per second, live and when the turn ends', async ($, on) => {
  const { clock } = engine(on, CLAUDE)
  on('turn.start', (_, e) => ({ turnId: e.turnId }))
  on('turn.complete', () => ({ text: '' }))
  on('turn.step', async function* (_, e) {
    yield { kind: 'text', index: 0, text: 'hello' } as never
    await clock.advance(2_000) // 100 tokens in 2 s
    const usage = { input_tokens: 1, output_tokens: 100, cache_read_input_tokens: 1_000, cache_creation_input_tokens: 500,
      model: 'claude-sonnet-5-5' }
    yield { kind: 'stop', stopReason: 'end_turn', usage } as never
    return { turnId: e.turnId, index: e.index, answer: 'hello', toolUses: [], stopReason: 'end_turn', usage }
  })
  await $.session.start(START)
  await $.turn.start({ turnId: 't1', text: 'hi' } as never)
  for await (const _ of $.turn.step({ turnId: 't1', index: 0, model: 'sonnet', messageCount: 1 })) {
    // drained
  }

  const working = await $.ui.mount({ ...BAND, props: { ...BAND.props, isWorking: true }, surface: 'terminal' })
  expect(await working.find({ type: 'Text', text: 'claude-sonnet-5-5 · 50 tok/s' })).toBeDefined()
  await working.unmount()
  await $.turn.complete({ turnId: 't1', reason: 'answer', answer: 'hello', durationMs: 1, isAborted: false })
  const idle = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect(await idle.find({ type: 'Text', text: 'Answered by claude-sonnet-5-5 50 tok/s 1.5k in, 100 out · 1.6k tokens (1.5k in, 100 out)' })).toBeDefined()
  await idle.unmount()
})
