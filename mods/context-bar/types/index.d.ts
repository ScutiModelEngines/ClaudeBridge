/** The context window as last measured. `tokens` is absent until a response of this conversation reported it. */
export type Fill = { window: number; tokens?: number }

/** One limit of the ChatGPT plan, as the bridge serves it. `resets_at` is Unix seconds. */
export type Limit = { used_percent: number; window_minutes: number; resets_at: number | null }

/** The plan limits as read at `at` (milliseconds). */
export type Plan = { at: number; limits: Limit[] }

declare module 'claude-code' {
  interface PluginState {
    'context-bar': { fill: Fill | null; plan: Plan | null }
  }
}
