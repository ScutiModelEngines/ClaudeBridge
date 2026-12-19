import { expect, test } from 'claude-code/testing'

test('the fourth identical call with the same result is refused', async ($, on) => {
  on('env.get', () => ({ value: '1' }))
  let ran = 0
  on('tool.call', () => { ran += 1; return { result: 'same' } })

  for (let i = 0; i < 3; i++) await $.tool.call({ tool: 'Bash', command: 'ls', description: `try ${i}` })
  const fourth = await $.tool.call({ tool: 'Bash', command: 'ls', description: 'again' })

  expect(fourth.deny).toContain('already ran 3 times')
  expect(ran).toBe(3)
})

test('a changing result or a file edit starts the count again', async ($, on) => {
  on('env.get', () => ({ value: '1' }))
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

test('repeated blocked calls open a circuit until the next prompt', async ($, on) => {
  on('env.get', () => ({ value: '1' }))
  let ran = 0
  on('tool.call', () => { ran += 1; return { result: 'same' } })
  for (let i = 0; i < 6; i++) await $.tool.call({ tool: 'Read', file_path: '/a' })
  const blocked = await $.tool.call({ tool: 'Bash', command: 'another command' })
  expect(blocked.deny).toContain('ClaudeBridge loop circuit open')
  expect(ran).toBe(3)
})

test('a session cannot restart or stop the bridge from a shell command', async ($, on) => {
  on('env.get', () => ({ value: '1' }))
  let ran = 0
  on('tool.call', () => { ran += 1; return { result: 'ok' } })
  const denied = await $.tool.call({ tool: 'Bash',
    command: "curl -X POST -H 'X-Bridge-UI: 1' -H 'Origin: http://127.0.0.1:29654' http://127.0.0.1:29654/web/api/restart" })
  expect(denied.deny).toContain('cannot be restarted or stopped from inside a session')
  expect((await $.tool.call({ tool: 'PowerShell', command: 'Invoke-WebRequest http://127.0.0.1:29654/web/api/stop' })).deny)
    .toContain('cannot be restarted or stopped from inside a session')
  expect((await $.tool.call({ tool: 'Bash', command: 'curl http://127.0.0.1:29654/health' })).deny).toBeUndefined()
  expect(ran).toBe(1)
})

test('workspace-wide sessions require an explicit repository for git', async ($, on) => {
  on('env.get', () => ({ value: '0' }))
  let ran = 0
  on('tool.call', () => { ran += 1; return { result: 'ok' } })
  expect((await $.tool.call({ tool: 'Bash', command: 'git status' })).deny).toContain('git -C')
  expect((await $.tool.call({ tool: 'Bash', command: 'git -C /project status' })).deny).toBeUndefined()
  expect(ran).toBe(1)
})

test('eight consecutive different tool errors open the circuit', async ($, on) => {
  on('env.get', () => ({ value: '1' }))
  let ran = 0
  on('tool.call', () => { ran += 1; return { isError: true, result: 'failed' } })
  for (let i = 0; i < 8; i++) await $.tool.call({ tool: 'Bash', command: `attempt ${i}` })
  expect((await $.tool.call({ tool: 'Bash', command: 'one more' })).deny).toContain('ClaudeBridge loop circuit open')
  expect(ran).toBe(8)
})

test('long shell output retains diagnostics and boundaries; reads retain first answer', async ($, on) => {
  on('env.get', () => ({ value: '1' }))
  const output = 'head' + 'a'.repeat(12000) + '\nerror: fixture\n' + 'b'.repeat(12000) + 'tail'
  on('tool.call', () => ({ result: output }))
  const shell = await $.tool.call({ tool: 'Bash', command: 'fixture' })
  expect(shell.result).toContain('ClaudeBridge omitted')
  expect(shell.result).toContain('error: fixture')
  expect(shell.result).toContain('tail')
  const read = await $.tool.call({ tool: 'Read', file_path: '/a' })
  expect(read.result).toBe(output)
  await $.tool.call({ tool: 'Read', file_path: '/a' })
  const repeat = await $.tool.call({ tool: 'Read', file_path: '/a' })
  expect(repeat.result).toContain('matches the previous full result')
})

test('native health command delegates metadata to the shared Python policy', async ($, on) => {
  const env: Record<string, string> = {
    CLAUDE_CODE_BRIDGE_NATIVE: '1',
    CLAUDE_CODE_BRIDGE_HOME: 'D:\\bridge',
    CLAUDE_CODE_BRIDGE_PROJECT: 'D:\\project',
  }
  on('env.get', (_, e) => ({value: env[e.name]}))
  on('session.info', () => ({value: {transcriptPath: 'D:\\fixture.jsonl'}}))
  on('session.usage', () => ({value: {startedAt: 0, context: {window: 1000, tokens: 800}, rateLimits: []}}))
  let payload: Record<string, unknown> = {}
  on('process.run', (_, e) => {
    payload = JSON.parse(e.argv[e.argv.length - 1] ?? '{}')
    return {value: {exitCode: 0, stdout: '{"checkpoint":{"outcome":"finished"}}', stderr: '', isStdoutTruncated: false, isStderrTruncated: false}}
  })
  const result = await $.command.run({command: 'bridge-session', args: 'health', origin: {kind: 'composer'}, presentation: {isFullscreen: false, columns: 80}})
  expect(result.text).toContain('finished')
  expect(payload.action).toBe('health')
  expect(payload.context).toEqual({used: 800, window: 1000})
})

test('shell deadline is shared and explicit timeout is preserved', async ($, on) => {
  on('env.get', (_, e) => ({value: e.name === 'BRIDGE_TOOL_TIMEOUT_MS' ? '5000' : undefined}))
  const timeouts: unknown[] = []
  on('tool.call', (_, e) => { timeouts.push((e as Record<string, unknown>).timeout); return {result: 'ok'} })
  await $.tool.call({tool: 'Bash', command: 'one'})
  await $.tool.call({tool: 'PowerShell', command: 'two', timeout: 9000})
  expect(timeouts).toEqual([5000, 9000])
})

test('native health persists tool start and result without command text', async ($, on) => {
  const env: Record<string, string> = {CLAUDE_CODE_BRIDGE_NATIVE: '1',
    CLAUDE_CODE_BRIDGE_HOME: 'D:\\bridge', CLAUDE_CODE_BRIDGE_PROJECT: 'D:\\project', BRIDGE_PROJECT_HAS_GIT: '1'}
  on('env.get', (_, e) => ({value: env[e.name]}))
  on('session.info', () => ({value: {transcriptPath: 'D:\\fixture.jsonl'}}))
  on('session.usage', () => ({value: {startedAt: 0, context: {window: 1000, tokens: 100}, rateLimits: []}}))
  const events: Record<string, unknown>[] = []
  on('process.run', (_, e) => {
    events.push(JSON.parse(e.argv[e.argv.length - 1] ?? '{}'))
    return {value: {exitCode: 0, stdout: '{}', stderr: '', isStdoutTruncated: false, isStderrTruncated: false}}
  })
  on('tool.call', () => ({result: 'private fixture output'}))
  await $.tool.call({tool: 'Bash', command: 'private fixture command'})
  expect(events.map(v => (v.event as Record<string, unknown>).type)).toEqual(['tool_use', 'tool_result'])
  expect(JSON.stringify(events)).not.toContain('private fixture')
})

test('terminal approval command is scoped to a task and one request', async ($, on) => {
  const env: Record<string, string> = {CLAUDE_CODE_BRIDGE_NATIVE: '1',
    CLAUDE_CODE_BRIDGE_HOME: 'D:\\bridge', CLAUDE_CODE_BRIDGE_PROJECT: 'D:\\project',
    CLAUDE_CODE_BRIDGE_PROVIDER: 'omniroute', CLAUDE_CODE_BRIDGE_LOCAL_PORT: '29654'}
  on('env.get', (_, e) => ({value: env[e.name]}))
  on('session.info', () => ({value: {transcriptPath: 'D:\\fixture.jsonl'}}))
  let payload: Record<string, unknown> = {}
  on('process.run', (_, e) => {
    payload = JSON.parse(e.argv[e.argv.length - 1] ?? '{}')
    return {value: {exitCode: 0, stdout: '{"requests":[]}', stderr: '', isStdoutTruncated: false, isStderrTruncated: false}}
  })
  await $.command.run({command: 'bridge-session', args: 'workflow allow task-id req-id', origin: {kind: 'composer'}, presentation: {isFullscreen: false, columns: 80}})
  expect(payload.action).toBe('permission')
  expect(payload.task_id).toBe('task-id')
  expect(payload.request_id).toBe('req-id')
  expect(payload.behavior).toBe('allow')
  expect(payload.provider).toBe('omniroute')
})
