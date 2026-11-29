/** A model tier, named as `/model` takes it. */
export type ModelTier = 'haiku' | 'sonnet' | 'opus' | 'fable'

/** An effort level, named as `/effort` takes it. */
export type EffortLevel = 'low' | 'medium' | 'high' | 'xhigh' | 'max'

declare module 'claude-code' {
  interface PluginState {
    'tier-picker': {
      /** True while a tier is picked anew for each prompt. */
      auto: boolean
      /** The tier `auto` chose last; null before its first choice. */
      picked: ModelTier | null
      /** The tier of the session's own model; null when it is not known. */
      tier: ModelTier | null
      /** The session's effort level; null when it is not known. */
      level: EffortLevel | null
      /** The model id set for each tier, none for Claude's own; null before it is read. */
      models: Record<ModelTier, string | undefined> | null
    }
  }
}
