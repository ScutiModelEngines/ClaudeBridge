import type { Register } from 'claude-code'

/** The same call may bring the same answer this many times; the next one is refused. */
const LIMIT = 3
const MAX_CALLS = 200
const EXEMPT = new Set(['TaskOutput', 'Monitor'])
const EDITS = new Set(['Edit', 'Write', 'NotebookEdit'])
const SHELLS = new Set(['Bash', 'PowerShell'])
/** Keys a tool.call event carries beside the tool's own arguments. */
const ENVELOPE = new Set(['tool', 'tool_use_id', 'agentId', 'requestMeta', 'consent'])
const NUMERIC = new Set(['offset', 'limit', 'head_limit'])
/** A router that half-parsed a tool call: the value holds the next argument's name and value. */
const GARBLED = /^([A-Za-z_][\w-]*)<\/arg_key><arg_value>([^<]*)$/

export function repair<T extends object>(input: T): T {
  let fixed: Record<string, unknown> | undefined
  for (const [key, value] of Object.entries(input)) {
    const match = typeof value === 'string' ? GARBLED.exec(value) : null
    if (match === null) continue
    const [, name = '', text = ''] = match
    fixed ??= { ...(input as Record<string, unknown>) }
    delete fixed[key]
    fixed[name] = NUMERIC.has(name) && /^\d+$/.test(text) ? Number(text) : text
  }
  return (fixed ?? input) as T
}

const stable = (value: unknown): string => {
  if (Array.isArray(value)) return `[${value.map(stable).join()}]`
  if (value === null || typeof value !== 'object') return JSON.stringify(value) ?? ''
  const entries = Object.entries(value).sort(([a], [b]) => a < b ? -1 : 1)
  return `{${entries.map(([key, item]) => `${JSON.stringify(key)}:${stable(item)}`).join()}}`
}

export const register: Register = on => {
  // By agent and call: the last answer and how many times in a row it came.
  const calls = new Map<string, { answer: string, count: number }>()

  on('prompt.submit', ($, e, next) => {
    calls.clear()
    return next(e)
  })

  on('tool.call', async ($, e, next) => {
    const call = repair(e)
    if (EXEMPT.has(call.tool)) return next(call)

    const args = Object.entries(call).filter(([key]) =>
      !ENVELOPE.has(key) && !(key === 'description' && SHELLS.has(call.tool)))
    const id = `${call.agentId ?? ''} ${call.tool} ${stable(Object.fromEntries(args))}`
    const seen = calls.get(id)
    if (seen !== undefined && seen.count >= LIMIT) {
      return {
        deny: `This exact ${call.tool} call already ran ${LIMIT} times with the same result. ` +
          'Use that result, or do something different.',
      }
    }

    const ran = await next(call)
    if (ran.deny !== undefined) return ran

    if (EDITS.has(call.tool) && !ran.isError) calls.clear()
    else {
      const answer = stable([ran.isError ?? false, ran.text ?? ran.result])
      calls.delete(id)  // re-inserted, so the oldest entry is the one dropped below
      calls.set(id, { answer, count: seen?.answer === answer ? seen.count + 1 : 1 })
      if (calls.size > MAX_CALLS) calls.delete(calls.keys().next().value!)
    }
    return ran
  }).catch(($, e, next) => next(e))  // fail open: a broken guard never stops a tool
}
