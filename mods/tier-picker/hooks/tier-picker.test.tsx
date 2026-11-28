import { expect, test } from 'claude-code/testing'
import type { TestBody } from 'claude-code/testing'

const BAND = {
  plugin: 'tier-picker',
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

const USAGE = {
  input_tokens: 1,
  output_tokens: 1,
  cache_read_input_tokens: 0,
  cache_creation_input_tokens: 0,
}

/** The engine beneath the mod: records each request and what the router was asked. */
function engine(on: Parameters<TestBody>[1], answer: string | null) {
  const sent: { model: string; effort: unknown }[] = []
  const routed: string[] = []
  const surfaces: ('terminal' | 'desktop')[] = ['terminal']

  on('session.surfaces', () => ({ value: surfaces }))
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

  return { sent, routed, surfaces }
}

async function turn($: Parameters<TestBody>[0], turnId: string, text: string, agentId?: string) {
  await $.turn.start({ turnId, text, agentId })

  for await (const _ of $.turn.step({ turnId, index: 0, model: 'session-model', effort: 'high', messageCount: 1, agentId })) {
    // The test engine streams nothing.
  }
}

test('nothing changes until a choice is made', async ($, on) => {
  const { sent, routed } = engine(on, 'opus')

  await turn($, 't1', 'hello')

  expect(sent).toEqual([{ model: 'session-model', effort: 'high' }])
  expect(routed).toEqual([])
})

test('the chosen tier and effort ride the request, and off gives them back', async ($, on) => {
  const { sent } = engine(on, 'opus')

  const ui = await $.ui.mount({ ...BAND, surface: 'terminal' })

  await ui.press({ key: 'model-fable' })
  await ui.press({ key: 'effort-max' })
  await turn($, 't1', 'hello')
  await ui.press({ key: 'model-off' })
  await ui.press({ key: 'effort-off' })
  await turn($, 't2', 'hello')

  expect(sent).toEqual([
    { model: 'fable', effort: 'max' },
    { model: 'session-model', effort: 'high' },
  ])
  await ui.unmount()
})

test('the desktop app and the editors get no rows', async ($, on) => {
  engine(on, 'opus')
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

test('without a terminal no choice acts', async ($, on) => {
  const { sent, routed, surfaces } = engine(on, 'opus')
  const ui = await $.ui.mount({ ...BAND, surface: 'terminal' })

  await ui.press({ key: 'model-auto' })
  await ui.press({ key: 'effort-max' })
  surfaces.splice(0, 1, 'desktop')
  await turn($, 't1', 'hello')

  expect(sent).toEqual([{ model: 'session-model', effort: 'high' }])
  expect(routed).toEqual([])
  await ui.unmount()
})

test('auto asks haiku once per prompt and shows its pick', async ($, on) => {
  const { sent, routed } = engine(on, 'Opus.')
  const ui = await $.ui.mount({ ...BAND, surface: 'terminal' })

  await ui.press({ key: 'model-auto' })
  await turn($, 't1', 'redesign the storage layer')
  await turn($, 't2', '')

  expect(routed).toEqual(['haiku'])
  expect(sent.map(request => request.model)).toEqual(['opus', 'opus'])
  expect(await ui.find({ type: 'Text', text: /last: opus/ })).toBeDefined()
  await ui.unmount()
})

for (const answer of [null, 'no idea']) {
  test(`auto falls back to sonnet when the router says ${answer}`, async ($, on) => {
    const { sent } = engine(on, answer)
    const ui = await $.ui.mount({ ...BAND, surface: 'terminal' })

    await ui.press({ key: 'model-auto' })
    await turn($, 't1', 'hello')

    expect(sent[0]?.model).toBe('sonnet')
    await ui.unmount()
  })
}

test('a subagent keeps its own model and effort', async ($, on) => {
  const { sent } = engine(on, 'opus')
  const ui = await $.ui.mount({ ...BAND, surface: 'terminal' })

  await ui.press({ key: 'model-opus' })
  await ui.press({ key: 'effort-low' })
  await turn($, 't1', 'search the code', 'agent-1')

  expect(sent).toEqual([{ model: 'session-model', effort: 'high' }])
  await ui.unmount()
})
