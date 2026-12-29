import type {ProviderRow, Settings} from "../../api/types"
import type {Store} from "../../store/types"
import {AUTO} from "../../lib/choices"
import {rankedProviders} from "../../lib/labels"

export const NO_FREE_MODEL = "FreeRouter has no model available right now. Choose another provider, or check FreeRouter under Connections."

/** What the dialog opens with. `resume` shows the saved conversations first. */
export interface NewSessionStart { folder?: string; resume?: boolean }

export interface SessionChoice { provider: string; model: string; effort: string; permission_mode: string }

// The defaults of the last open, so the form is never empty while the fresh ones load.
export const cache: {defaults: Settings | null} = {defaults: null}

// From the welcome screen a new session starts on FreeRouter while one of its models is available, else on Claude.
// From a chat (`current`) the dialog starts on what that chat uses.
export function startChoice(defaults: Settings, providers: readonly ProviderRow[], current?: Partial<SessionChoice> & {auto?: boolean},
  keep?: Partial<SessionChoice>): SessionChoice {
  const free = providers.find(({id}) => id === "freemodels")
  const freeUp = free?.models?.some((model) => !free.unavailable_models?.includes(model))
  const reuse = current && rankedProviders(providers).some(({id, usable}) => id === current.provider && usable !== false)
    ? current : undefined
  const provider = keep?.provider || reuse?.provider || (freeUp ? "freemodels" : "claude")
  return {
    provider,
    model: keep?.model || (reuse ? reuse.auto ? AUTO : reuse.model : provider === defaults.default_provider ? defaults.default_model : "") || "",
    effort: keep?.effort || reuse?.effort || defaults.default_effort,
    permission_mode: keep?.permission_mode || reuse?.permission_mode || defaults.default_permission_mode,
  }
}

// Resolves once a session's event stream is open and its history has stopped arriving (nothing new for 300 ms),
// or after up to 8 s. Only changes to that session restart the wait.
export function sessionLoaded(store: Store, id: string, cap = 8000): Promise<void> {
  return new Promise((resolve) => {
    let quiet: ReturnType<typeof setTimeout> | undefined
    let seen = ""
    const done = () => { clearTimeout(quiet); clearTimeout(limit); off(); resolve() }
    const check = () => {
      const target = store.state.byId[id]
      if (target?.connection !== "open" || target.loading === true) return
      const signature = target.messages.length + ":" + (target.tools?.size ?? 0) + ":" + target.status
      if (signature === seen && quiet) return
      seen = signature
      clearTimeout(quiet)
      quiet = setTimeout(done, 300)
    }
    const off = store.subscribe(check)
    const limit = setTimeout(done, cap)
    check()
  })
}
