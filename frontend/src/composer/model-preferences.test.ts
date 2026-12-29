import {beforeEach, describe, expect, test} from "vitest"
import {
  AUTO, isFavorite, groupModels, modelId, modelPreferences, preferencesScope, reloadModelPreferences,
  rememberSelection, retryModelPreferences, toggleFavorite,
} from "./model-preferences"

// This machine's Node 26 ships an experimental `localStorage` global that is undefined and
// shadows the one jsdom would give the test, so storage is stubbed here (the same reason
// src/lib/last-count.test.ts and src/ui/theme.test.ts fail on it).
function memoryStorage(): Storage {
  const map = new Map<string, string>()
  return {
    get length() { return map.size },
    clear: () => map.clear(),
    getItem: (key: string) => map.get(key) ?? null,
    key: (index: number) => [...map.keys()][index] ?? null,
    removeItem: (key: string) => { map.delete(key) },
    setItem: (key: string, value: string) => { map.set(key, String(value)) },
  }
}

const option = (value: string) => ({value, label: value, group: 0})
const ids = (items: {value: string}[]) => items.map((each) => each.value)
let storage: Storage

beforeEach(() => {
  storage = memoryStorage()
  Object.defineProperty(globalThis, "localStorage", {value: storage, configurable: true, writable: true})
  modelPreferences.value = {favorites: [], recents: [], saveFailed: false}
  reloadModelPreferences()
})

describe("model preferences", () => {
  test("the same model id on two providers is two entries", () => {
    const claude = modelId("claude", "sonnet")
    const codex = modelId("codex", "sonnet")
    expect(toggleFavorite(claude)).toBe(true)
    expect(isFavorite(claude)).toBe(true)
    expect(isFavorite(codex)).toBe(false)
    const grouped = groupModels([option("sonnet")], "codex")
    expect(grouped.favorites).toHaveLength(0)
    expect(ids(grouped.remaining)).toEqual(["sonnet"])
  })

  test("starring does not change the selection or the recents", () => {
    toggleFavorite(modelId("codex", "gpt-6.1-terra"))
    expect(modelPreferences.value.recents).toHaveLength(0)
    const grouped = groupModels([option("gpt-6.1-terra")], "codex", [], "gpt-6.1-terra")
    expect(ids(grouped.favorites)).toEqual(["gpt-6.1-terra"])
    expect(ids(grouped.remaining)).toEqual([])
  })

  test("favorites come first, then the five latest distinct picks, then the rest", () => {
    for (const model of ["a", "b", "c", "d", "e", "f"]) rememberSelection(modelId("codex", model))
    rememberSelection(modelId("codex", "c")) // an old pick comes back to the front, still one entry
    toggleFavorite(modelId("codex", "z"))
    const grouped = groupModels([option("a"), option("b"), option("c"), option("d"), option("e"), option("f"), option("z")], "codex")
    expect(ids(grouped.favorites)).toEqual(["z"])
    expect(ids(grouped.recents)).toEqual(["c", "f", "e", "d", "b"]) // newest first, five, distinct
    expect(ids(grouped.remaining)).toEqual(["a"])
  })

  test("no more than five recents are kept", () => {
    for (const model of ["a", "b", "c", "d", "e", "f", "g"]) rememberSelection(modelId("codex", model))
    expect(modelPreferences.value.recents).toHaveLength(5)
  })

  test("a favorite that disappears and returns comes back", () => {
    toggleFavorite(modelId("codex", "gone"))
    expect(groupModels([option("here")], "codex").favorites).toHaveLength(0)
    const back = groupModels([option("here"), option("gone")], "codex")
    expect(ids(back.favorites)).toEqual(["gone"])
  })

  test("unavailable models are hidden", () => {
    rememberSelection(modelId("codex", "dead"))
    const grouped = groupModels([option("dead"), option("live")], "codex", ["dead"])
    expect(ids(grouped.favorites)).toEqual([])
    expect(ids(grouped.recents)).toEqual([])
    expect(ids(grouped.remaining)).toEqual(["live"])
  })

  test("the current selection stays in the list when it would otherwise be hidden", () => {
    const grouped = groupModels([option("dead"), option("live")], "codex", ["dead"], "dead")
    expect(ids(grouped.recents)).toEqual([])
    expect(ids(grouped.remaining)).toEqual(["dead", "live"])
  })

  test("auto never moves recents", () => {
    rememberSelection(modelId("codex", "a"))
    rememberSelection(AUTO)
    expect(modelPreferences.value.recents).toEqual([modelId("codex", "a")])
  })

  test("a failed save is reported and can be retried", () => {
    const setItem = storage.setItem
    storage.setItem = () => { throw new Error("quota") }
    expect(toggleFavorite(modelId("codex", "a"))).toBe(false)
    expect(modelPreferences.value.saveFailed).toBe(true)
    storage.setItem = setItem
    expect(modelPreferences.value.favorites).toEqual([modelId("codex", "a")]) // still chosen, unsaved
    expect(retryModelPreferences()).toBe(true)
    expect(modelPreferences.value.saveFailed).toBe(false)
    reloadModelPreferences()
    expect(modelPreferences.value.favorites).toEqual([modelId("codex", "a")])
  })

  test("scopes: device on localhost, memory everywhere else", () => {
    expect(preferencesScope({hostname: "localhost"} as Location)).toBe("device")
    expect(preferencesScope({hostname: "127.0.0.1"} as Location)).toBe("device")
    expect(preferencesScope({hostname: "[::1]"} as Location)).toBe("device")
    expect(preferencesScope({hostname: "bridge.example.com"} as Location)).toBe("memory")
    expect(preferencesScope({hostname: "192.168.1.20"} as Location)).toBe("memory")
  })
})
