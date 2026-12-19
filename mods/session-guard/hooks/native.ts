import type { EngineInterface, Register } from 'claude-code'

/** Native-terminal transport only. Policy, storage and workflow validation are Python-owned. */
async function invoke($: EngineInterface, action: string, payload: Record<string, unknown> = {}) {
  const home = await $.env.get('CLAUDE_CODE_BRIDGE_HOME')
  const cwd = await $.env.get('CLAUDE_CODE_BRIDGE_PROJECT')
  const { transcriptPath } = await $.session.info()
  if (!home || ((action === 'event' || action === 'workflow') && (!cwd || !transcriptPath))) return { error: 'No native session transcript yet.' }
  const run = await $.process.run([
    home + '\\.venv\\Scripts\\python.exe', home + '\\tools\\session_control.py',
    action, JSON.stringify({ ...payload, transcript: transcriptPath, ...(action === 'event' ? {cwd} : {}) }),
  ], {timeoutMs: action === 'workflow' ? 30_000 : 8_000})
  return JSON.parse(run.stdout.trim())
}

async function event($: EngineInterface, action: string, extra: Record<string, unknown> = {}) {
  let context: {used?: number, window?: number} = {}
  try {
    const reading = (await $.session.usage()).context
    context = {used: reading.tokens, window: reading.window}
  } catch { /* tool lifecycle metadata does not require a context reading */ }
  return invoke($, 'event', {action, context, ...extra})
}

async function enabled($: EngineInterface) { return await $.env.get('CLAUDE_CODE_BRIDGE_NATIVE') === '1' }
const help = 'Usage: /bridge-session [health | threshold 0/30-100-by-5 | context | analytics | diagnostics | mcp list | mcp enable SERVER-ID | mcp disable SERVER-ID | workflow list | workflow import JSON-array | workflow start TASK-ID | workflow complete TASK-ID [review] | workflow permissions TASK-ID | workflow allow TASK-ID REQUEST-ID | workflow deny TASK-ID REQUEST-ID [reason] | workflow inspect TASK-ID | workflow stop TASK-ID | workflow reset TASK-ID]'

let serial = Promise.resolve<unknown>(undefined)
let sequence = 0
// The sidecar is an atomic read/modify/write; serialize parallel tool events and turn boundaries.
function persist($: EngineInterface, action: string, extra: Record<string, unknown> = {}) {
    const run = serial.then(() => event($, action, extra))
    serial = run.catch(() => undefined)
    return run
  }
export async function startNativeTool($: EngineInterface, args: Record<string, unknown>): Promise<string | undefined> {
    try {
      if (!await enabled($)) return
      const tool = String(args.tool)
      const id = String(args.tool_use_id || 'native-' + ++sequence)
      const path = ['Edit', 'Write', 'NotebookEdit'].includes(tool) ? args.file_path ?? args.notebook_path : undefined
      await persist($, 'tool', {event: {type: 'tool_use', name: tool, tool_use_id: id,
        input: typeof path === 'string' ? {file_path: path} : {}}})
      return id
    } catch { return undefined }
  }
export async function finishNativeTool($: EngineInterface, id: string | undefined, failed: boolean) {
    if (id) await persist($, 'tool', {event: {type: 'tool_result', tool_use_id: id, is_error: failed}}).catch(() => undefined)
  }

export const registerNative: Register = on => {
  let registered = false
  let compacting = false
  on('session.measure', async ($, e, next) => {
    try {
      if (await enabled($)) await persist($, 'measure', {context: {used: e.context.tokens, window: e.context.window}})
    } catch { /* continue even if the sidecar is unavailable */ }
    return next(e)
  })
  on('session.start', async ($, e, next) => {
    const result = await next(e)
    try {
      if (!registered && await enabled($)) {
        await $.command.register({name: 'bridge-session', description: 'Session health, context and shared task workflows', immediate: true})
        registered = true
      }
    } catch { /* The interactive session must still start. */ }
    return result
  })

  on('turn.start', async ($, e, next) => {
    try {
      if (!compacting && e.agentId === undefined && await enabled($)) await persist($, 'start', {chars: e.text.length})
    } catch { /* No metadata should block a user turn. */ }
    return next(e)
  })

  on('turn.complete', async ($, e, next) => {
    const result = await next(e)
    try {
      if (!compacting && e.agentId === undefined && await enabled($)) {
        const health = await persist($, 'finish', {aborted: e.isAborted})
        if (health.compact_due && !e.isAborted) {
          compacting = true
          try { await $.command.run({command: 'compact', args: ''}) }
          finally { compacting = false }
        }
      }
    } catch { /* Native Claude Code continues even if local metadata or compaction fails. */ }
    return result
  })

  on('command.run', {command: 'bridge-session'}, async ($, e) => {
    try {
      const args = e.args.trim()
      const [action] = args.split(/\s+/)
      let data: unknown
      if (!args || action === 'health') data = await persist($, 'health')
      else if (action === 'threshold') data = await persist($, 'threshold', {threshold: Number(args.slice(action.length).trim())})
      else if (action === 'context') {
        const result = await $.command.run({command: 'context', args: ''})
        data = await persist($, 'context_report', {report: result.text ?? ''})
      } else if (action === 'mcp') {
        const [, verb = 'list', serverId] = args.split(/\s+/)
        if (verb !== 'list' && (!['enable', 'disable'].includes(verb) || !serverId)) return {text: help}
        data = await invoke($, 'mcp', {action: verb, server_id: serverId})
      } else if (action === 'analytics' || action === 'diagnostics') data = await invoke($, action)
      else if (action === 'workflow') {
        const rest = args.slice(action.length).trim()
        const [verb, id] = rest.split(/\s+/)
        const port = Number(await $.env.get('CLAUDE_CODE_BRIDGE_LOCAL_PORT') || '29654')
        const provider = await $.env.get('CLAUDE_CODE_BRIDGE_PROVIDER')
        const effort = await $.env.get('CLAUDE_CODE_BRIDGE_EFFORT') || 'medium'
        const payload: Record<string, unknown> = {action: verb || 'list', port, provider, effort}
        if (verb === 'import') payload.plan = JSON.parse(rest.slice(verb.length).trim())
        else if (['start', 'complete', 'inspect', 'stop', 'reset', 'permissions'].includes(verb ?? '') && id) {
          payload.task_id = id
          if (verb === 'complete') payload.review = rest.slice(verb.length).trim().slice(id.length).trim()
        } else if ((verb === 'allow' || verb === 'deny') && id) {
          if (e.origin?.kind !== 'composer') return {text: 'Type the permission decision yourself in the terminal.'}
          const remainder = rest.slice(verb.length).trim().slice(id.length).trim()
          const [requestId] = remainder.split(/\s+/)
          if (!requestId) return {text: help}
          Object.assign(payload, {action: 'permission', task_id: id, request_id: requestId, behavior: verb})
          if (verb === 'deny') payload.message = remainder.slice(requestId.length).trim() || 'Denied by the user'
        } else if (verb && verb !== 'list') return {text: help}
        data = await invoke($, 'workflow', payload)
        if (Array.isArray(data)) data = data.map(task => ({
          id: task.id, title: task.title, status: task.status, depends_on: task.depends_on, files: task.files,
          result: task.result, review: task.review, workspace_changes: task.workspace_changes,
          child: task.session_id ? 'http://127.0.0.1:' + port + '/web/?session=' + task.session_id : undefined,
        }))
      } else return {text: help}
      return {text: JSON.stringify(data, null, 2)}
    } catch { return {text: 'ClaudeBridge session operation failed. Check the bridge virtual environment and command arguments.'} }
  })
}
