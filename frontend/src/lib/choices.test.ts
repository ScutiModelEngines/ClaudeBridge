import {expect, test} from "vitest"
import type {ProviderRow} from "../api/types"
import {modelChoices, providerChoices} from "./choices"
import {providerLabel, selectableProviders} from "./labels"
import {nextTab} from "./tabs"

const providers: ProviderRow[] = [
  {id: "freemodels", label: "FreeRouter", selectable: true},
  {id: "codex", label: "Codex", usable: false, models: ["haiku", "sonnet"]},
  {id: "omniroute", label: "OmniRoute", selectable: false},
]

test("Provider pickers omit router sources, but legacy sessions keep their labels", () => {
  expect(selectableProviders(providers).map(({id}) => id)).toEqual(["freemodels", "codex"])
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

test("Tabs wrap with arrow, Home and End keys", () => {
  const keys = ["benchmark", "status", "sources"]
  expect(nextTab("benchmark", keys, "ArrowLeft")).toBe("sources")
  expect(nextTab("sources", keys, "ArrowRight")).toBe("benchmark")
  expect(nextTab("sources", keys, "Home")).toBe("benchmark")
  expect(nextTab("benchmark", keys, "End")).toBe("sources")
  expect(nextTab("status", keys, "Enter")).toBe(null)
})
