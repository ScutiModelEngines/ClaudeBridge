/** Where a session's requests go. */
export type Provider = 'codex' | 'claude' | 'freellmapi' | 'omniroute'

declare module 'claude-code' {
  interface PluginState {
    'provider-picker': {
      /** The provider in force; `broken` after a switch that stopped half way, null outside run.bat. */
      current: Provider | 'broken' | null
      /** The provider picked while a turn ran, taken when it ends; null when none waits. */
      waiting: Provider | null
    }
  }
}
