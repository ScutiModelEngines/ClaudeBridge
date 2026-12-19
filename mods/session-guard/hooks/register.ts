import type { Register } from 'claude-code'
import { registerNative, startNativeTool, finishNativeTool } from './native'

/** The same call may bring the same answer this many times; the next one is refused. */
const LIMIT = 3
const MAX_CALLS = 200
const EXEMPT = new Set(['TaskOutput', 'Monitor', 'AskUserQuestion'])
const BLOCK_LIMIT = 3
const STOP_MARKER = 'ClaudeBridge loop circuit open'
const EDITS = new Set(['Edit', 'Write', 'NotebookEdit'])
const SHELLS = new Set(['Bash', 'PowerShell'])
const LIFECYCLE = /\/web\/api\/(?:restart|stop|update)\b|stop-bridge\.ps1\b|apply-update\.ps1\b|setup\.bat\s+(?:stop|restart)\b/i
/** Keys a tool.call event carries beside the tool's own arguments. */
const ENVELOPE = new Set(['tool', 'tool_use_id', 'agentId', 'requestMeta', 'consent'])
const NUMERIC = new Set(['offset', 'limit', 'head_limit', 'timeout'])
/** A router that half-parsed a tool call: the value holds the next argument's name and value. */
const GARBLED = /^([A-Za-z_][\w-]*)<\/arg_key><arg_value>([^<]*)$/

export function repair<T extends object>(input: T): T {
  let fixed: Record<string, unknown> | undefined
  for (const [key, value] of Object.entries(input)) {
    const match = typeof value === 'string' ? GARBLED.exec(value) : null
    if (match === null) {
      if (NUMERIC.has(key) && typeof value === 'string' && /^\d+$/.test(value) && Number.isSafeInteger(Number(value))) {
        fixed ??= { ...(input as Record<string, unknown>) }
        fixed[key] = Number(value)
      }
      continue
    }
    const [, name = '', text = ''] = match
    fixed ??= { ...(input as Record<string, unknown>) }
    if (name !== key && Object.prototype.hasOwnProperty.call(input, name)) continue
    delete fixed[key]
    fixed[name] = NUMERIC.has(name) && /^\d+$/.test(text) ? Number(text) : text
  }
  return (fixed ?? input) as T
}

// Do not truncate source reads, structured results, failures, or permission decisions.
export function compactOutput(tool: string, output: string): string {
  if (!['Bash', 'PowerShell', 'Grep', 'Glob'].includes(tool) || output.length <= 24000) return output
  const middle = output.slice(10000, -10000)
  const important = middle.split(/\r?\n/).filter(line => /\b(error|failed|warning|exception|timeout)\b/i.test(line)).join('\n').slice(0, 2000)
  return output.slice(0, 10000) + '\n[ClaudeBridge omitted ' + middle.length +
    ' characters; narrow the command/search for the complete output. Selected diagnostics:\n' +
    important + ']\n' + output.slice(-10000)
}

const stable = (value: unknown): string => {
  if (Array.isArray(value)) return `[${value.map(stable).join()}]`
  if (value === null || typeof value !== 'object') return JSON.stringify(value) ?? ''
  const entries = Object.entries(value).sort(([a], [b]) => a < b ? -1 : 1)
  return `{${entries.map(([key, item]) => `${JSON.stringify(key)}:${stable(item)}`).join()}}`
}

export const register: Register = on => {
  registerNative(on)
  const calls = new Map<string, { answer: string, count: number }>()
  const strikes = new Map<string, number>()
  const paused = new Map<string, string>()
  const failures = new Map<string, number>()

  on('prompt.submit', ($, e, next) => {
    calls.clear()
    strikes.clear()
    paused.clear()
    failures.clear()
    return next(e)
  })

  on('tool.call', async ($, e, next) => {
    let call = repair(e)
    if (SHELLS.has(call.tool)) {
      const args = call as Record<string, unknown>
      let timeout = 120000
      try {
        const configured = Number(await $.env.get('BRIDGE_TOOL_TIMEOUT_MS'))
        if (Number.isSafeInteger(configured) && configured >= 1000 && configured <= 600000) timeout = configured
      } catch { /* use the shared default */ }
      if (args.timeout === undefined) call = {...call, timeout}
    }
    if (EXEMPT.has(call.tool)) {
      const trace = await startNativeTool($, call as Record<string, unknown>)
      try {
        const result = await next(call)
        await finishNativeTool($, trace, Boolean(result.isError || result.deny !== undefined))
        return result
      } catch (error) {
        await finishNativeTool($, trace, true)
        throw error
      }
    }
    const agent = call.agentId ?? ''
    const prefix = JSON.stringify(agent) + ' '
    const stop = () => ({deny: STOP_MARKER + ' (' + (paused.get(agent) ?? 'unknown') + '): stop using tools, report the blocker and wait for the user. A new user prompt resets the circuit.'})
    if (paused.has(agent)) return stop()
    // On workspace-wide sessions, plain git commands are almost always targeting the wrong directory.
    // A cd, git -C or an explicitly supplied --git-dir is still available to the model.
    let hasGit: string | undefined
    if (SHELLS.has(call.tool)) {
      // A missing environment hook must not disable duplicate-call recovery.
      try { hasGit = await $.env.get('BRIDGE_PROJECT_HAS_GIT') } catch { /* unknown project */ }
    }
    if (SHELLS.has(call.tool)) {
      const command = String((call as Record<string, unknown>).command ?? '')
      if (LIFECYCLE.test(command)) {
        return {deny: 'ClaudeBridge cannot be restarted or stopped from inside a session: it would kill this session mid-task. Tell the user to use the Restart bridge button in the web UI.'}
      }
      if (hasGit === '0'
          && /^\s*git\s+(status|diff|log|add|commit|push|pull|fetch|checkout|switch|branch|merge|reset|restore|rev-parse|show)\b/i.test(command)) {
        return {deny: 'The session folder is not a Git repository. Use git -C <absolute project directory> instead.'}
      }
    }
    const args = Object.entries(call).filter(([key]) =>
      !ENVELOPE.has(key) && !(key === 'description' && SHELLS.has(call.tool)))
    const id = prefix + call.tool + ' ' + stable(Object.fromEntries(args))
    const seen = calls.get(id)
    if (seen !== undefined && seen.count >= LIMIT) {
      const count = (strikes.get(agent) ?? 0) + 1
      strikes.set(agent, count)
      if (count >= BLOCK_LIMIT) {
        paused.set(agent, `the same ${call.tool} call was repeated with the same result, ${count} refusals in a row`)
        return stop()
      }
      return {
        deny: `This exact ${call.tool} call already ran ${LIMIT} times with the same result. ` +
          (count === 1 ? 'Use that result, or do something different.' :
            'Repeated recovery failed. Do not retry this or another previously blocked call. Choose a new approach or ask the user.'),
      }
    }

    const trace = await startNativeTool($, call as Record<string, unknown>)
    let ran
    try {
      ran = await next(call)
    } catch (error) {
      await finishNativeTool($, trace, true)
      throw error
    }
    await finishNativeTool($, trace, Boolean(ran.isError || ran.deny !== undefined))
    if (ran.isError || ran.deny !== undefined) {
      const failed = (failures.get(agent) ?? 0) + 1
      failures.set(agent, failed)
      if (failed >= 8) paused.set(agent, `${failed} tool calls in a row failed, the last was ${call.tool}`)
    } else {
      failures.delete(agent)
    }
    if (EDITS.has(call.tool) && !ran.isError && ran.deny === undefined) {
      // A confirmed edit can invalidate previous reads. Do not replay stale results.
      for (const key of calls.keys()) if (key.startsWith(prefix)) calls.delete(key)
      strikes.delete(agent)
    } else {
      // Count repeated permission denials too; never override the original permission decision.
      const answer = stable([ran.isError ?? false, ran.deny, ran.text ?? ran.result])
      calls.delete(id)
      calls.set(id, { answer, count: seen?.answer === answer ? seen.count + 1 : 1 })
      if (calls.size > MAX_CALLS) calls.delete(calls.keys().next().value!)
    }
    if (!ran.isError && ran.deny === undefined) {
      // The read was actually performed and permission checked; equality is with the original result.
      if (call.tool === 'Read' && seen?.count && seen.answer === calls.get(id)?.answer) {
        const value = ran.text ?? ran.result
        if (typeof value === 'string' && value.length > 12000 && seen.count >= 2) {
          const note = '[ClaudeBridge: this successful Read matches the previous full result in this turn. Use that result or request a narrower range.]'
          if (ran.text === undefined) return { ...ran, result: note }
          if (ran.result === undefined) return { ...ran, text: note }
        }
      }
      if (typeof ran.result === 'string' && ran.text === undefined)
        return { ...ran, result: compactOutput(call.tool, ran.result) }
      if (typeof ran.text === 'string' && ran.result === undefined)
        return { ...ran, text: compactOutput(call.tool, ran.text) }
    }
    return ran
  })
}
