import { expect, test } from 'claude-code/testing'
import type { TestBody } from 'claude-code/testing'

const BAND = {
  plugin: 'context-bar',
  component: 'AbovePrompt',
  props: {
    hasSurvey: false,
    isCollapsed: false,
    isWorking: false,
    maxRows: 10,
    bodyColumns: 52,
    scroll: { offset: 0, bodyRows: 9 },
    view: {},
  },
} as const

/** The engine beneath the mod: a context window the test fills and empties. */
function engine(on: Parameters<TestBody>[1]) {
  const context: { window: number; tokens?: number } = { window: 200_000 }

  on('session.usage', () => ({ value: { startedAt: 0, context: { ...context }, rateLimits: [] } }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('session.measure', (_, e) => ({ changed: e.changed }))
  on('command.run', () => ({ text: '' }))
  on('ui.render', ($, e) => {
    const { Text } = $.ui.resolve(e)

    return <Text>engine</Text>
  })

  return context
}

const START = { cwd: '/', surface: 'terminal', isInteractive: true } as const

const measure = ($: Parameters<TestBody>[0], tokens: number) =>
  $.session.measure({ context: { window: 200_000, tokens }, rateLimits: [], changed: ['context'] })

test('before a response the bar is empty and names the window', async ($, on) => {
  engine(on)
  await $.session.start(START)
  const ui = await $.ui.mount({ ...BAND, surface: 'terminal' })

  expect(await ui.find({ type: 'Text', text: 'no reading yet · 200k' })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: '░'.repeat(20) })).toBeDefined()
  await ui.unmount()
})

for (const [tokens, cells, color, words] of [
  [4000, 0, 'success', '2% · 4.0k / 200k'],
  [100_000, 10, 'success', '50% · 100k / 200k'],
  [140_000, 14, 'warning', '70% · 140k / 200k'],
  [260_000, 20, 'error', '130% · 260k / 200k'],
] as const) {
  test(`${tokens} tokens fill ${cells} of 20 cells`, async ($, on) => {
    engine(on)
    const ui = await $.ui.mount({ ...BAND, surface: 'terminal' })

    await measure($, tokens)

    expect(await ui.find({ type: 'Text', text: words })).toBeDefined()

    if (cells > 0) {
      const bar = await ui.find({ type: 'Text', text: '█'.repeat(cells) })
      expect((bar?.props as { color?: string } | undefined)?.color).toBe(color)
    }

    await ui.unmount()
  })
}

test('clearing the conversation empties the bar', async ($, on) => {
  engine(on)
  const ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  const presentation = { isFullscreen: false, columns: 80 }

  await measure($, 100_000)
  await $.command.run({ command: 'clear', args: '', origin: { kind: 'composer' }, presentation })

  expect(await ui.find({ type: 'Text', text: /no reading yet/ })).toBeDefined()
  await ui.unmount()
})

test('the desktop app and the editors get no bar', async ($, on) => {
  engine(on)
  await $.session.start(START)

  for (const surface of ['desktop', 'vscode', 'mobile'] as const) {
    const ui = await $.ui.mount({ ...BAND, surface })

    expect(await ui.find({ type: 'Text', text: /context|reading/ })).toBeUndefined()
    await ui.unmount()
  }
})
