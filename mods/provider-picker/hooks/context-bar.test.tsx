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
    bodyColumns: 52,
    scroll: { offset: 0, bodyRows: 9 },
    view: {},
  },
} as const

const BRIDGE = 'http://127.0.0.1:29654'
const NOW = 1_000_000 // seconds

/** The two limits of a ChatGPT plan: 2 h 14 min and 5 days 3 h before their resets. */
const WINDOWS = [
  { used_percent: 3, window_minutes: 300, resets_at: NOW + 2 * 3600 + 14 * 60 },
  { used_percent: 92.4, window_minutes: 10_080, resets_at: NOW + 5 * 86_400 + 3 * 3600 },
]

/** The engine beneath the mod: a context window the test fills, and a bridge that serves plan limits. */
function engine(on: Parameters<TestBody>[1], base = BRIDGE, router?: string) {
  const context: { window: number; tokens?: number } = { window: 200_000 }
  const bridge: { windows: unknown; isDown: boolean; asked: string[] } = { windows: [], isDown: false, asked: [] }
  const clock = mock.clock(on, { now: NOW * 1000 })

  mock.env(on, { ANTHROPIC_BASE_URL: base, CLAUDE_CODE_BRIDGE_PROVIDER: router ? 'deepseek' : base === BRIDGE ? 'codex' : 'claude', ...(router ? { CLAUDE_CODE_BRIDGE_ROUTER: router } : {}) })
  on('http.fetch', (_, e) => {
    bridge.asked.push(e.url)

    if (bridge.isDown) {
      return { deny: 'refused' }
    }

    return { value: { status: 200, ok: true, headers: {}, text: JSON.stringify({ windows: bridge.windows }) } }
  })
  on('session.usage', () => ({ value: { startedAt: 0, context: { ...context }, rateLimits: [] } }))
  on('session.model', () => ({ value: 'sonnet' }))
  on('settings.read', () => ({ value: {} }))
  on('command.register', (_, e) => ({ value: { command: e.name } }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('session.measure', (_, e) => ({ changed: e.changed }))
  on('command.run', () => ({ text: '' }))
  on('ui.render', ($, e) => {
    const { Text } = $.ui.resolve(e)

    return <Text>engine</Text>
  })

  return { bridge, clock }
}

const START = { cwd: '/', surface: 'terminal', isInteractive: true } as const

const measure = ($: Parameters<TestBody>[0], tokens: number) =>
  $.session.measure({ context: { window: 200_000, tokens }, rateLimits: [], changed: ['context'] })

test('before a response the bar is empty and the limits wait', async ($, on) => {
  engine(on)
  await $.session.start(START)
  const ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  await ui.press({ key: 'limits' })

  expect(await ui.find({ type: 'Text', text: 'no reading yet · 200k window' })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: '[........]' })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /waiting for first Codex reading/ })).toBeDefined()
  await ui.unmount()
})

for (const [tokens, cells, color, words] of [
  [4000, 0, 'success', '2% · 4.0k / 200k'],
  [100_000, 4, 'success', '50% · 100k / 200k'],
  [140_000, 6, 'warning', '70% WARN · 140k / 200k'],
  [260_000, 8, 'error', '130% CRIT · 260k / 200k'],
] as const) {
  test(`${tokens} tokens fill ${cells} of 8 cells`, async ($, on) => {
    engine(on)
    await $.session.start(START)
    const ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
    await ui.press({ key: 'limits' })

    await measure($, tokens)

    expect(await ui.find({ type: 'Text', text: words })).toBeDefined()
    expect(await ui.find({ type: 'Text', text: 'Ctx ' + words.split(' ·')[0] })).toBeDefined()

    if (cells > 0) {
      const bar = await ui.find({ type: 'Text', text: '[' + '#'.repeat(cells) + '.'.repeat(8 - cells) + ']' })
      expect((bar?.props as { color?: string } | undefined)?.color).toBe(color)
    }

    await ui.unmount()
  })
}

test('the 5 hour and weekly limits show with their resets', async ($, on) => {
  const { bridge } = engine(on)
  await $.session.start(START)
  bridge.asked.length = 0
  bridge.windows = WINDOWS
  const ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  await ui.press({ key: 'limits' })

  await measure($, 4000)

  expect(bridge.asked).toEqual([`${BRIDGE}/quota`])

  for (const text of [/^5 hour /, '3% · resets in 2h 14m', /^weekly /, '92% CRIT · resets in 5d 3h']) {
    expect(await ui.find({ type: 'Text', text })).toBeDefined()
  }

  await ui.unmount()
})

test('the limits are read again each minute, and a passed reset says so', async ($, on) => {
  const { bridge, clock } = engine(on)
  bridge.windows = [{ used_percent: 40, window_minutes: 300, resets_at: NOW + 90 }]
  await $.session.start(START)
  const ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  await ui.press({ key: 'limits' })

  expect(await ui.find({ type: 'Text', text: '40% · resets in 2m' })).toBeDefined()
  await clock.advance(60_000)
  expect(await ui.find({ type: 'Text', text: '40% · resets in 1m' })).toBeDefined()
  await clock.advance(60_000)
  expect(await ui.find({ type: 'Text', text: 'reset · no new reading' })).toBeDefined()
  await ui.unmount()
})

test('a closed bridge or a wrong answer keeps the last reading', async ($, on) => {
  const { bridge } = engine(on)
  await $.session.start(START)
  bridge.windows = [WINDOWS[0]]
  const ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  await ui.press({ key: 'limits' })

  await measure($, 4000)
  bridge.isDown = true
  await measure($, 5000)
  bridge.isDown = false
  bridge.windows = 'nonsense'
  await measure($, 6000)

  expect(await ui.find({ type: 'Text', text: '3% · resets in 2h 14m' })).toBeDefined()
  await ui.unmount()
})

test('only the local bridge is ever asked', async ($, on) => {
  const { bridge } = engine(on, 'https://api.anthropic.com')

  await $.session.start(START)
  await measure($, 4000)

  expect(bridge.asked).toEqual([])
})

test('a loopback router shows context without fetching or displaying plan limits', async ($, on) => {
  const { bridge, clock } = engine(on, BRIDGE, 'DeepSeek API')
  await $.session.start(START)
  await measure($, 4000)
  await clock.advance(60_000)
  const ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  await ui.press({ key: 'limits' })

  expect(await ui.find({ type: 'Text', text: '2% · 4.0k / 200k' })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /limits/ })).toBeUndefined()
  expect(bridge.asked).toEqual([])
  await ui.unmount()
})

test('clearing the conversation empties the bar', async ($, on) => {
  engine(on)
  await $.session.start(START)
  const ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  await ui.press({ key: 'limits' })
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
