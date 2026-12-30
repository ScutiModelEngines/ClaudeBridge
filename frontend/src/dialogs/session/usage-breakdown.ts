import type {StoreState} from "../../store/types"
import type {Event} from "../../api/types"

const fields = ["inputTokens", "outputTokens", "cacheReadInputTokens", "cacheCreationInputTokens"]
const counts = () => fields.map(() => ({sum: 0, known: 0, missing: 0}))
type Counts = ReturnType<typeof counts>

function add(total: Counts, model: Record<string, unknown>) {
  fields.forEach((key, i) => {
    const value = model[key]
    if (typeof value === "number" && Number.isSafeInteger(value) && value >= 0) {
      total[i].sum += value
      total[i].known++
    } else total[i].missing++
  })
}

function format(total: Counts) {
  return total.map(n => n.known ? n.sum.toLocaleString() + (n.missing ? "+" : "") : "—").join(" / ")
}

export function usageReport(state: StoreState) {
  const chat = state.byId[state.activeId ?? ""]
  if (!chat) return "Select a chat to see usage."
  const source = chat.meta.claude_session_id || state.activeId
  const byModel = new Map<string, Counts>()
  const all = counts()
  const turns: string[] = []
  const seen = new Set<string>()
  let charged = 0, micros = 0, covered = 0
  for (const message of chat.messages) {
    const done = message.done
    if (!done || message.role !== "assistant") continue
    if (message.message_id && seen.has(message.message_id)) continue
    if (message.message_id) seen.add(message.message_id)
    const data = done.breakdown as Event["breakdown"]
    const label = "Turn " + (turns.length + 1)
    if (!data || data.source !== source) {
      turns.push(label + (data ? " · inherited" : " · historical") + " · " + (done.tokens ?? "—") + " tokens, excluded")
      continue
    }
    covered++
    const turn = counts()
    const names: string[] = []
    for (const row of data.models) {
      const name = [done.provider, row.model].filter(Boolean).join(" / ") || "Unknown model"
      names.push(name)
      const model = byModel.get(name) ?? counts()
      byModel.set(name, model)
      for (const target of [all, turn, model]) add(target, row)
    }
    const cost = data.usd
    if (typeof cost === "number") {
      micros += Math.round(cost * 1e6)
      charged++
    }
    turns.push([label + (data.failed ? " (failed)" : ""), names.join(", "), format(turn),
      typeof cost === "number" ? "$" + cost.toFixed(6) : "Cost unknown"].join(" · "))
  }
  return ["Input / output / cache read / cache write", "— unknown   + partial",
    "", "Recorded totals · " + format(all), covered + " of " + turns.length + " recorded turns included",
    "Claude Code reported USD · " + (charged ? "$" + (micros / 1e6).toFixed(6) : "unknown") +
      " (" + charged + (charged === 1 ? " turn)" : " turns)"), "Subscription usage does not establish a bill.",
    "", "By model", ...Array.from(byModel, ([name, totals]) => name + " · " + format(totals)),
    "", "By turn", ...turns].join("\n")
}
