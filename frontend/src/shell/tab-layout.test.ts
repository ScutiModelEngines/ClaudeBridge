import {beforeEach, expect, test} from "vitest"
import type {SessionRow} from "../api/types"
import {useLayout} from "./layout"
import {moveTab, pruneGroups, tabItems} from "./tab-layout"

const sessions = ["c", "b", "a"].map((id) => ({id})) as SessionRow[] // newest first
const layout = useLayout(true)
const shown = () => [...tabItems(sessions, layout).values()].map((tabs) => tabs.map(({id}) => id).join("+"))

beforeEach(() => {
  layout.tabs = []
  layout.groups.clear()
})

test("New tabs land on the right and a drop moves a tab", () => {
  expect(shown()).toEqual(["a", "b", "c"])
  moveTab(true, sessions, "tab:c", "tab:a", "before")
  expect(shown()).toEqual(["c", "a", "b"])
})

test("Merging groups two tabs, and a group of one dissolves", () => {
  moveTab(true, sessions, "tab:c", "tab:a", "merge")
  expect(shown()).toEqual(["a+c", "b"])
  pruneGroups(true, sessions.filter(({id}) => id !== "c"))
  expect(layout.groups.size).toBe(0)
})
