import type {Insights} from "../../api/types"
import type {SessionState, StoreState} from "../../store/types"
import {modeLabels, modelLabel, providerLabel, titleCase} from "../../lib/labels"

export type ReportKind = "analytics" | "review" | "audit" | "board"
export interface Report { title: string; text: string }

const words = (name: string) => name.replace(/_/g, " ")

function sessionReport(state: StoreState, session: SessionState | undefined): string {
  const meta = session?.meta
  if (!meta) return "Select a session."
  const checkpoint = meta.checkpoint
  const running = checkpoint?.active_tools as Record<string, {name: string; started_at: number}> | undefined
  const context = checkpoint?.context as {percent: number; mcp_percent: number} | undefined
  const label = (id: string) => providerLabel(id, state.providers)
  return [
    "Current session",
    [label(meta.provider ?? ""), modelLabel(state.providers, meta.provider ?? "", meta.model ?? ""),
      meta.effort ? titleCase(meta.effort) + " effort" : "",
      modeLabels[meta.permission_mode as keyof typeof modeLabels], meta.cwd].filter(Boolean).join(" · "),
    ...(meta.project?.markers?.length ? ["Project markers: " + meta.project.markers.join(", ")] : []),
    "Health: " + (session?.status || "Unknown"),
    ...Object.values(running || {}).map((tool) => {
      const seconds = Math.max(0, Math.round(Date.now() / 1000 - tool.started_at))
      return "Active tool: " + tool.name + " (" + seconds + "s" + (seconds >= 120 ? "; long-running or awaiting permission" : "") + ")"
    }),
    ...(checkpoint?.last_error_class ? ["Last classified error: " + checkpoint.last_error_class] : []),
    ...(context ? ["Last measured context: " + context.percent + "%",
      "MCP context share: " + context.mcp_percent + "% (review enabled MCP servers if high)"] : []),
    ...Object.entries(meta.metrics || {}).map(([name, value]) => words(name) + ": "
      + (typeof value === "number" ? value.toLocaleString(undefined, {maximumFractionDigits: 2}) : value)),
    ...(checkpoint?.at ? ["Last checkpoint: " + new Date(checkpoint.at * 1000).toLocaleString(),
      "Outcome: " + checkpoint.outcome, ...Object.entries(checkpoint.task_counts || {}).map(([status, count]) => status + " tasks: " + count)] : []),
    "", "Open sessions by provider",
    ...[...new Set(state.sessions.map((row) => row.provider))].map((provider) => {
      const rows = state.sessions.filter((row) => row.provider === provider)
      const turns = rows.reduce((total, row) => total + (row.metrics?.turns ?? 0), 0)
      const errors = rows.reduce((total, row) => total + (row.metrics?.tool_errors ?? 0), 0)
      return label(provider) + ": " + rows.length + " sessions, " + turns + " turns, " + errors + " tool errors"
    }),
  ].join("\n") || "No recorded turns yet."
}

export function buildReport(kind: ReportKind, state: StoreState): Report {
  const session = state.activeId === null ? undefined : state.byId[state.activeId]
  const tools = [...(session?.tools?.values() ?? [])]
  if (kind === "review") return {title: "Review", text: tools.filter(({name}) => name === "Edit" || name === "Write")
    .map(({name, input}) => name + " · " + ((input as {file_path?: string} | undefined)?.file_path ?? "File change")).join("\n")
    || "No file changes recorded."}
  if (kind === "audit") return {title: "Audit", text: tools.filter(({name}) => name)
    .map(({name, complete, is_error: failed}) => name + " · " + (failed ? "Failed" : complete ? "Complete" : "Running")).join("\n")
    || "No tool calls recorded."}
  if (kind === "board") return {title: "Board", text: session?.todos
    .map(({content, status}) => titleCase(words(status)) + " · " + content).join("\n") || "No tasks recorded."}
  return {title: "Analytics", text: sessionReport(state, session)}
}

export const plainReport = (data: object): string =>
  Object.entries(data).map(([key, value]) => words(key) + ": " + value).join("\n")

export function insightsReport(data: Insights): string {
  if (!data.sessions) return plainReport(data)
  const groups = new Map<string, {sessions: number; calls: number; errors: Record<string, number>; models: Record<string, Record<string, number>>}>()
  for (const row of data.sessions) {
    const group = groups.get(row.origin) ?? {sessions: 0, calls: 0, errors: {}, models: {}}
    group.sessions++
    group.calls += row.tool_calls
    for (const [name, count] of Object.entries(row.tool_errors)) group.errors[name] = (group.errors[name] || 0) + count
    for (const [model, usage] of Object.entries(row.models)) {
      const total = group.models[model] ||= {messages: 0, input_tokens: 0, output_tokens: 0, cache_read_input_tokens: 0}
      for (const field of Object.keys(total)) total[field] += usage[field as keyof typeof usage] || 0
    }
    groups.set(row.origin, group)
  }
  const lines = [data.scope, "", ...[...groups].flatMap(([origin, group]) => [
    origin + ": " + group.sessions + " conversations, " + group.calls + " tool calls",
    ...Object.entries(group.errors).map(([name, count]) => "  " + words(name) + ": " + count),
    ...Object.entries(group.models).map(([name, usage]) => "  " + name + ": " + usage.messages + " responses, "
      + usage.input_tokens.toLocaleString() + " input, " + usage.output_tokens.toLocaleString() + " output, "
      + usage.cache_read_input_tokens.toLocaleString() + " cached tokens"), ""])]
  if (!groups.size) lines.push("No recent transcripts found.")
  return lines.join("\n").trimEnd()
}
