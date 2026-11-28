/** The context window as last measured. `tokens` is absent until a response of this conversation reported it. */
export type Fill = { window: number; tokens?: number }

declare module 'claude-code' {
  interface PluginState {
    'context-bar': { fill: Fill | null }
  }
}
