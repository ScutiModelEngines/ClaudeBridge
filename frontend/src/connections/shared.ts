import {ref} from "vue"
import type {Connection, TierModels, Transport} from "../api/types"

export type TierId = keyof TierModels

export const TIER_FIELDS: readonly (readonly [TierId, string])[] =
  [["haiku", "Light"], ["sonnet", "Standard"], ["opus", "Heavy"], ["fable", "Extreme"]]
// API providers whose tier models are picked from their catalog.
export const PICKERS = ["openai", "anthropic", "deepseek", "minimax"]

export const NO_CATALOG: Record<string, string> = {
  codex: "Codex has not cached a model list yet. Open Codex once, then refresh.",
  claude: "No model list: save an Anthropic API key in the Anthropic API connection.",
  anthropic: "No model list: save the API key first.",
  openai: "No model list: save the API key first.",
  deepseek: "No model list: save the API key first.",
  minimax: "MiniMax publishes no model list: only the shipped models are offered.",
}

// What a panel needs from the dialog around it.
export interface PanelHost {
  report: (text: string, error?: boolean) => void
  // A standing note of a panel shows in the footer while that panel is open.
  standing: (text: string) => void
  update: (row: Connection) => Promise<void>
}

export const messageOf = (failure: unknown): string => failure instanceof Error ? failure.message : String(failure)

export const statusText = (row: Connection): string => row.kind === "claude" ? "Built in"
  : row.ready ? "Ready" : row.kind === "codex" ? "Not signed in" : "Not set up"

export function infoText({kind}: Connection): string {
  if (kind === "codex") return ""
  if (kind === "claude") return "Claude Code uses its own sign-in. To sign in or change the account, run claude in a terminal and type /login."
  if (kind === "freerouter") return "FreeRouter picks a free provider and model for each request. Providers, models, benchmarks and keys are managed on its own page. Requests go through this bridge."
  return "Requests go directly from Claude Code to this endpoint. The key is stored on this PC and never shown again."
    + (kind === "router" ? " The web search server uses it too." : "")
}

// Runs a button's work and keeps its result in the footer too, where a long text can be read after the popover left.
export async function reported(host: PanelHost, start: string, work: () => Promise<string | undefined>) {
  host.report(start)
  try {
    const text = await work()
    if (text !== undefined) host.report(text)
    return text
  } catch (failure) {
    host.report(messageOf(failure), true)
    throw failure
  }
}

export function useConnectionTest(api: Transport, provider: Connection, host: PanelHost) {
  const busy = ref(false)
  const listOnly = provider.kind === "router" // reads the model list; the others answer one request
  const freeRouter = provider.kind === "freerouter"
  const title = listOnly ? "Checks the saved model list without sending a generation request."
    : freeRouter ? undefined : "Sends one short request; it costs a few tokens."
  const work = () => reported(host, "Testing…", async () => {
    if (listOnly) return `Connected. ${(await api.listModels(provider.id)).models.length} model IDs listed.`
    const {ok, message} = await api.testRoute(provider.id, freeRouter ? undefined : "sonnet")
    if (!ok) throw new Error(message)
    return message
  })
  // A test nobody pressed for: the button spins, the result goes to the footer only.
  async function auto() {
    busy.value = true
    await work().catch(() => {})
    busy.value = false
  }
  return {busy, title, work, auto}
}

// Asks the catalog again (the server drops its cached list) and hands the answer to `apply`.
export function useCatalogRefresh(api: Transport, provider: Connection, host: PanelHost,
  apply: (data: Awaited<ReturnType<Transport["modelUpdates"]>>) => void) {
  return () => reported(host, "Checking the model catalog…", async () => {
    const data = await api.modelUpdates(provider.id, true)
    apply(data)
    if (data.checked === false) throw new Error(NO_CATALOG[provider.id] ?? "Could not read the model catalog.")
    return "Model catalog checked."
  })
}
