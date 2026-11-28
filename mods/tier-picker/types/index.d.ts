/** A model tier, named as `--model` takes it. */
export type ModelTier = 'haiku' | 'sonnet' | 'opus' | 'fable'

/** `off` leaves the session's model alone; `auto` picks a tier for each prompt. */
export type ModelChoice = 'off' | 'auto' | ModelTier

/** `off` leaves the session's effort alone. */
export type EffortChoice = 'off' | 'low' | 'medium' | 'high' | 'xhigh' | 'max'

declare module 'claude-code' {
  interface PluginState {
    'tier-picker': {
      model: ModelChoice
      effort: EffortChoice
      /** The tier `auto` chose last; null before its first choice. */
      picked: ModelTier | null
    }
  }
}
