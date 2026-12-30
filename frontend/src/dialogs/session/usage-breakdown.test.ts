import {expect, test} from "vitest"
import type {StoreState} from "../../store/types"
import {usageReport} from "./usage-breakdown"

test("replayed and inherited answers cannot inflate totals", () => {
  const answer = (message_id: string, source: string, usd: number | null) => ({
    role: "assistant", message_id, done: {provider: "claude", breakdown: {source, usd,
      models: [{model: "a", inputTokens: 3, outputTokens: 5, cacheReadInputTokens: 2}]}}
  })
  const messages = [answer("1", "old", 5), answer("2", "new", 0.05), answer("2", "new", 0.05), answer("3", "new", null)]
  const text = usageReport({activeId: "new", byId: {new: {meta: {}, messages}}} as unknown as StoreState)
  expect(text).toContain("6 / 10 / 4 / —")
  expect(text).toContain("$0.050000 (1 turn)")
  expect(text).toContain("2 of 3")
  expect(text).toContain("Cost unknown")
})
