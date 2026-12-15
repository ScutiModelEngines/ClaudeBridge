import { expect, test } from 'claude-code/testing'

test('the fourth identical call with the same result is refused', async ($, on) => {
  let ran = 0
  on('tool.call', () => { ran += 1; return { result: 'same' } })

  for (let i = 0; i < 3; i++) await $.tool.call({ tool: 'Bash', command: 'ls', description: `try ${i}` })
  const fourth = await $.tool.call({ tool: 'Bash', command: 'ls', description: 'again' })

  expect(fourth.deny).toContain('already ran 3 times')
  expect(ran).toBe(3)
})

test('a changing result or a file edit starts the count again', async ($, on) => {
  let ran = 0
  on('tool.call', (_, e) => { ran += 1; return { result: e.tool === 'Bash' && e.command === 'poll' ? `${ran}` : 'same' } })

  for (let i = 0; i < 6; i++) await $.tool.call({ tool: 'Bash', command: 'poll' })
  for (let i = 0; i < 3; i++) await $.tool.call({ tool: 'Bash', command: 'ls' })
  await $.tool.call({ tool: 'Edit', file_path: '/a', old_string: 'a', new_string: 'b' })
  const after = await $.tool.call({ tool: 'Bash', command: 'ls' })

  expect(after.deny).toBeUndefined()
  expect(ran).toBe(11)
})

test('a garbled argument is split into the one it holds', async ($, on) => {
  let got: Record<string, unknown> = {}
  on('tool.call', (_, e) => { got = e as never; return { result: 'ok' } })

  await $.tool.call({ tool: 'Read', file_path: '/a', pages: 'offset</arg_key><arg_value>320' })

  expect(got['offset']).toBe(320)
  expect(got['pages']).toBeUndefined()
})
