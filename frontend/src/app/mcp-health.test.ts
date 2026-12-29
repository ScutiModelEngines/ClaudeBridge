import {expect, test, vi} from "vitest"
import type {McpServer, Transport} from "../api/types"
import {useMcpHealth} from "./mcp-health"

test("deduplicates checks and drops results after edits", async () => {
  const checkMcpHealth = vi.fn().mockResolvedValue({state: "healthy", checked_at: 20, reason: null})
  const health = useMcpHealth({checkMcpHealth} as unknown as Transport)
  const servers = [{id: "test", enabled: true, ready: true}] as McpServer[]
  health.sync(servers)
  const first = health.check("test")
  void health.check("test")
  expect(checkMcpHealth).toHaveBeenCalledTimes(1)
  health.sync(servers)
  await first
  expect(health.row("test")).toBeNull()
  await health.check("test")
  expect(health.row("test")?.phase).toBe("healthy")
})
