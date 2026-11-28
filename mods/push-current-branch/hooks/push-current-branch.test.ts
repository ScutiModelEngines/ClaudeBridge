import { expect, test } from 'claude-code/testing'

const ENGINE = { plugin: 'engine', tier: 'core' } as const

const GIT = [
  '# Git',
  '- Commit or push only when the user asks. If on the default branch, branch first.',
  '- Do not commit files that likely contain secrets.',
].join('\n')

test('the branch-first rule is replaced and the other git rules stay', async ($, on) => {
  on('tool.describe', (_, e) => ({ description: e.description }))

  const { description } = await $.tool.describe({ tool: 'Bash', description: GIT, provider: ENGINE })

  expect(description).not.toContain('branch first')
  expect(description).toContain('Commit or push only when the user asks.')
  expect(description).toContain('create a branch only when the user asks.')
  expect(description).toContain('Do not commit files that likely contain secrets.')
})

test('a description without the rule is left alone', async ($, on) => {
  on('tool.describe', (_, e) => ({ description: e.description, isDeferred: true }))

  const result = await $.tool.describe({ tool: 'Read', description: 'Reads a file.', provider: ENGINE })

  expect(result).toEqual({ description: 'Reads a file.', isDeferred: true })
})
