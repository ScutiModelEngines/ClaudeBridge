import {reactive} from "vue"
import type {McpHealth, McpServer, Transport} from "../api/types"

/** The state shown for one server: a check result, a running check, or nothing yet. */
export type HealthPhase = McpHealth["state"] | "checking"

export interface HealthRow {
  phase: HealthPhase
  checked_at: number
  /** A fixed reason code from the bridge; never a raw response or message. */
  reason: string | null
}

/** Wording for each fixed reason code. An unknown code falls back to the server's own problem. */
const REASON_TEXT: Record<string, string> = {
  unavailable: "That server is not in the catalog.",
  "not-configured": "The server has no saved settings yet.",
  disabled: "The server is switched off.",
  "not-set-up": "The bridge is not set up, so this server cannot run.",
  "no-command": "The server's command was not found.",
  "not-installed": "The server's launcher is not installed.",
  "unsupported-transport": "This kind of server cannot be checked.",
  "timed-out": "No answer within five seconds.",
  "did-not-answer": "The server did not answer as an MCP server.",
}

const PHASE_TEXT: Record<HealthPhase, string> = {
  healthy: "Healthy",
  failed: "Failed",
  unverified: "Unverified",
  checking: "Checking…",
}

export const phaseText = (phase: HealthPhase) => PHASE_TEXT[phase] ?? "Unknown"

export const reasonText = (reason: string | null) => reason ? REASON_TEXT[reason] ?? null : null

/** "just now", "3 min ago", or a short clock time for anything older than an hour. */
export function checkedText(seconds: number, now: number = Date.now()): string {
  if (!seconds) return ""
  const age = Math.max(0, Math.floor(now / 1000) - seconds)
  if (age < 60) return "just now"
  if (age < 3600) return `${Math.floor(age / 60)} min ago`
  return new Date(seconds * 1000).toLocaleTimeString([], {hour: "numeric", minute: "2-digit"})
}

/**
 * Health of the configured MCP servers. A check runs only when the user asks for one,
 * one server at a time; the same server clicked twice while it runs is one check. A
 * result that arrives after the configuration changed is discarded, so a stale state
 * never attaches to a server that was since edited, switched or removed.
 */
export function useMcpHealth(api: Transport) {
  const rows = reactive(new Map<string, HealthRow>())
  const checking = reactive(new Set<string>())

  // A check in flight is stamped with the sync it started under; a result is kept only
  // while that stamp is still current, so a configuration change retires every check.
  let revision = 0
  const stamp = new Map<string, number>()

  /** Called whenever the server list is (re)loaded. Drops states the new list should not keep. */
  function sync(servers: McpServer[]) {
    revision++
    const live = new Map(servers.map((server) => [server.id, server]))
    rows.clear()
    checking.clear()
    stamp.clear()
    for (const id of live.keys()) stamp.set(id, revision)
  }

  function row(id: string): HealthRow | null {
    return rows.get(id) ?? null
  }

  function current(id: string, mine: number): boolean {
    return stamp.get(id) === mine
  }

  async function check(id: string): Promise<void> {
    if (checking.has(id)) return
    checking.add(id)
    const mine = revision
    rows.set(id, {phase: "checking", checked_at: rows.get(id)?.checked_at ?? 0, reason: null})
    try {
      const answer = await api.checkMcpHealth(id)
      if (current(id, mine)) rows.set(id, {phase: answer.state, checked_at: answer.checked_at, reason: answer.reason})
    } catch {
      if (current(id, mine)) rows.set(id, {phase: "unverified", checked_at: rows.get(id)?.checked_at ?? 0, reason: null})
    } finally {
      if (current(id, mine)) checking.delete(id)
    }
  }

  function clear(id: string) {
    rows.delete(id)
  }

  return {rows, checking, sync, row, check, clear}
}

export type McpHealthStore = ReturnType<typeof useMcpHealth>
