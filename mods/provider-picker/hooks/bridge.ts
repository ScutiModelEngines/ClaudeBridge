import type { EngineInterface, Register } from 'claude-code'

/** Offers "/bridge" in sessions that cli.bat started. */
export async function startBridge($: EngineInterface): Promise<void> {
  if ((await $.env.get('CLAUDE_CODE_BRIDGE_HOME')) === undefined) return

  await $.command.register({
    name: 'bridge',
    description: 'Open another bridge session (cli.bat) in a new terminal tab',
    // Another session is wanted while this one still answers, too.
    immediate: true,
  })
}

export const registerBridge: Register = on => {
  on('command.run', { command: 'bridge' }, async $ => {
    const folder = await $.env.get('CLAUDE_CODE_BRIDGE_HOME')
    // The script runs in the session's folder and returns at once: the new tab goes on by itself.
    const run = await $.process
      .run(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', `${folder}\\tools\\new-session.ps1`], {
        timeoutMs: 20_000,
      })
      .catch(() => undefined)

    return {
      text: run?.exitCode === 0
        ? 'A new bridge session is opening. Answer its questions there.'
        : 'Could not open a new bridge session. Start cli.bat by hand.',
    }
  })
}
