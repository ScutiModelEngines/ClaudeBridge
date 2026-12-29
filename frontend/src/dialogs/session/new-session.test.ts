import {expect, test} from "vitest"
import type {ProviderRow, Settings} from "../../api/types"
import {availableModels} from "../../lib/choices"
import {startChoice} from "./new-session"

const free = (down: string[]) => ({id: "freemodels", models: ["light", "standard"], unavailable_models: down})
const rows = (down: string[], codexUsable = true) =>
  [free(down), {id: "codex", usable: codexUsable, models: ["sonnet"]}, {id: "claude", models: ["haiku", "sonnet"]}] as ProviderRow[]
const defaults = {default_provider: "claude", default_model: "haiku", default_effort: "high", default_permission_mode: "default"} as Settings

test("A new session starts on FreeRouter while a model is up, else on Claude with the default model", () => {
  expect(startChoice(defaults, rows(["light"])).provider).toBe("freemodels")
  expect(startChoice(defaults, rows(["light", "standard"]))).toMatchObject({provider: "claude", model: "haiku"})
})

test("From a chat it keeps that chat's provider unless it is unusable", () => {
  const chat = {provider: "codex", model: "sonnet"}
  expect(startChoice(defaults, rows([]), chat)).toMatchObject(chat)
  expect(startChoice(defaults, rows([], false), chat).provider).toBe("freemodels")
  expect(startChoice(defaults, rows([]), {...chat, auto: true}).model).toBe("auto")
})

test("A provider's default model from Connections is preselected while it is available", () => {
  const list = (down: string[]) => [{...free(down), default_model: "light"},
    {id: "openrouter", models: ["haiku", "sonnet", "default"], default_model: "default"}] as ProviderRow[]
  expect(availableModels(list([]), "openrouter").value).toBe("default")
  expect(availableModels(list([]), "openrouter", "haiku").value).toBe("haiku")
  expect(availableModels(list([]), "freemodels").value).toBe("light")
  expect(availableModels(list(["light"]), "freemodels").value).toBe("standard")
})

test("An unavailable model is disabled and never preselected on FreeRouter", () => {
  const {options, value} = availableModels(rows(["light"]), "freemodels", "light")
  expect(options.find((option) => option.value === "light")).toMatchObject({disabled: true})
  expect(value).toBe("standard")
  expect(availableModels(rows(["light", "standard"]), "freemodels").value).toBe("")
})
