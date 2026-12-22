/** Where a session's requests go. */
export type Provider = 'codex' | 'claude' | 'freellmapi' | 'omniroute' | 'freemodels' | 'minimax' | 'deepseek' | 'openai' | 'anthropic'

export type Panel = 'provider' | 'model' | 'effort' | 'limits'
export type ModelTier = 'haiku' | 'sonnet' | 'opus' | 'fable'
export type EffortLevel = 'low' | 'medium' | 'high' | 'xhigh' | 'max'

/** Tokens are absent until a response measures the context. */
export type Fill = { window: number; tokens?: number }
export type Limit = { used_percent: number; window_minutes: number; resets_at: number | null }
export type Plan = { at: number; limits: Limit[] }
/** The FreeRouter source and model answering this session, as the bridge last reported. */
export type Route = { source: string; model: string; tokens_per_s?: number | null; min?: number; max?: number }
/** A model's output tokens per second: of one response, or averaged over a turn. */
export type Speed = { model: string; tokens_per_s: number; min?: number; max?: number }

declare module 'claude-code' {
  interface PluginState {
    'provider-picker': {
      /** The provider in force; `broken` after a switch that stopped half way, null outside run.bat. */
      current: Provider | 'broken' | null
      /** The provider picked while a turn ran, taken when it ends; null when none waits. */
      waiting: Provider | null
      panel: Panel | null
      freeChoices: { id: `freemodels-${string}`; label: string; available: boolean }[]
      fill: Fill | null
      plan: Plan | null
      route: Route | null
      /** Every FreeRouter source and model that answered the last finished turn. */
      worked: Route[]
      /** The model of the last finished response and its rate. */
      speed: Speed | null
      /** Each model's average rate over the last finished turn. */
      speeds: Speed[]
      auto: boolean
      picked: ModelTier | null
      tier: ModelTier | null
      level: EffortLevel | null
      models: Record<ModelTier, string | undefined> | null
    }
  }
}
