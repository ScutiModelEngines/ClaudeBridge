import {expect, test} from "vitest"
import type {ProviderRow} from "../api/types"
import {autoChoice, modelChoices, providerChoices} from "./choices"
import {providerLabel, rankedProviders} from "./labels"
import {nextTab} from "./tabs"

const providers: ProviderRow[] = [
  {id: "freemodels", label: "FreeRouter"},
  {id: "codex", label: "Codex", usable: false, models: ["haiku", "sonnet"]},
]

test("Providers come in their own order, and turns of retired routers keep their names", () => {
  expect(rankedProviders([...providers].reverse()).map(({id}) => id)).toEqual(["freemodels", "codex"])
  expect(providerLabel("omniroute", providers)).toBe("OmniRoute")
})

test("An unusable provider is disabled unless it is already chosen", () => {
  const codex = (selected: string) => providerChoices(providers, selected).find(({value}) => value === "codex")
  expect(codex("")).toMatchObject({label: "Codex (Unavailable)", disabled: true})
  expect(codex("codex")?.disabled).toBe(false)
})

test("A saved model the provider no longer lists stays in the choices", () => {
  expect(modelChoices(providers, "codex", "gone").map(({value}) => value)).toEqual(["haiku", "sonnet", "gone"])
})

test("Auto is offered only where Light, Standard and Heavy exist", () => {
  const full: ProviderRow = {id: "claude", label: "Claude", models: ["haiku", "sonnet", "opus"]}
  expect(autoChoice([...providers, full], "claude").map(({value}) => value)).toEqual(["auto"])
  expect(autoChoice(providers, "codex")).toEqual([])
  expect(autoChoice(providers, "freemodels")).toEqual([])
  const free: ProviderRow = {id: "freemodels", label: "FreeRouter", models: ["freemodels-light", "freemodels-standard", "freemodels-heavy"]}
  expect(autoChoice([free], "freemodels").map(({value}) => value)).toEqual(["auto"])
})

test("Tabs wrap with arrow, Home and End keys", () => {
  const keys = ["benchmark", "status", "sources"]
  expect(nextTab("benchmark", keys, "ArrowLeft")).toBe("sources")
  expect(nextTab("sources", keys, "ArrowRight")).toBe("benchmark")
  expect(nextTab("sources", keys, "Home")).toBe("benchmark")
  expect(nextTab("benchmark", keys, "End")).toBe("sources")
  expect(nextTab("status", keys, "Enter")).toBe(null)
})
