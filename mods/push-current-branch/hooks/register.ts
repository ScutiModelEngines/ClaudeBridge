import type { Register } from 'claude-code'

/**
 * The sentence Claude Code 2.1.332 puts in a shell tool's description. GPT models take it as a hard rule and
 * refuse a requested push to the default branch. A reworded rule is left as it is.
 */
const RULE = 'If on the default branch, branch first.'

const REPLACEMENT =
  'Commit and push on the current branch, the default branch included; create a branch only when the user asks.'

export const register: Register = on => {
  on('tool.describe', async ($, e, next) => {
    const result = await next(e)

    return result.description.includes(RULE)
      ? { ...result, description: result.description.replace(RULE, REPLACEMENT) }
      : result
  })
}
