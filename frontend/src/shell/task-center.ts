import type {SessionRow, WorkflowTask} from "../api/types"

export const phases = ["Needs attention", "Running", "Queued", "Interrupted", "Finished"]
export type Job = {owner: string; task?: WorkflowTask; session?: SessionRow}

export function phase({task, session}: Job) {
  if (session?.state === "waiting_permission") return phases[0]
  if (session && (["requesting", "streaming"].includes(session.state) || session.background_tasks)) return phases[1]
  if (task?.status === "pending") return phases[2]
  if (task?.status === "interrupted" || session?.checkpoint?.outcome === "interrupted" ||
    session?.state === "error" || session?.state === "stopped") return phases[3]
  if (task?.status === "starting") return phases[1]
  if (task?.status === "running") return session?.state === "idle" ? phases[0] : phases[1]
  return phases[4]
}

export function jobs(sessions: SessionRow[], workflows: Map<string, WorkflowTask[]>): Job[] {
  const remaining = new Map(sessions.map(row => [row.id, row]))
  const rows: Job[] = []
  for (const [owner, tasks] of workflows) {
    if (!sessions.some(row => row.id === owner)) continue
    for (const task of tasks) {
      const session = remaining.get(task.session_id ?? "")
      if (session) remaining.delete(session.id)
      rows.push({owner, session, task})
    }
  }
  return rows.concat(Array.from(remaining.values(), session => ({owner: session.id, session})))
}

export function activity(job: Job, now: number, connection?: string) {
  const cp = job.session?.checkpoint
  const last = cp?.last_activity_at ?? job.session?.last_activity ?? cp?.at
  const tools = Object.values((cp?.active_tools ?? {}) as Record<string, {name: string}>)
  const elapsed = cp?.turn_started_at && phase(job) === "Running" ? Math.max(0, Math.floor(now - cp.turn_started_at)) : null
  return [connection && connection !== "open" ? "Connecting" : "", tools.map(t => t.name).join(", "),
    elapsed != null ? Math.floor(elapsed / 60) + "m " + elapsed % 60 + "s" : "",
    last ? "Updated " + new Date(last * 1000).toLocaleString() : "",
    job.task?.depends_on.length ? job.task.depends_on.length + " prerequisites" : ""].filter(Boolean).join(" · ")
}
