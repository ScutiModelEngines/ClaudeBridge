import {describe, expect, it} from "vitest"
import {markdown, matches, report} from "./commands"

describe("command palette", () => {
  it("matches aliases and titles in any order", () => {
    expect(matches("CHAT alpha", "Switch to Alpha", "chat")).toBe(true)
    expect(matches("beta", "Switch to Alpha", "chat")).toBe(false)
  })
  it("exports only visible text and attachment names", () => {
    expect(markdown([
      {role: "system", blocks: [{type: "text", text: "hidden"}]},
      {role: "user", blocks: [{type: "image", name: "/private/file.png", data: "bytes"}]},
      {role: "assistant", blocks: [{type: "thinking", text: "hidden"}, {type: "text", text: "**你好**"},
        {type: "tool_result", content: "hidden"}]},
    ])).toBe("## User\n\n[Attachment: file.png]\n\n## Assistant\n\n**你好**")
  })
  it("drops arbitrary metadata and malformed versions", () => {
    const json = report([{id: "private", usable: true}], "Linux private", 200, "private")
    expect(json).not.toContain("private")
    expect(JSON.parse(json)).toEqual({schema: 1, collected: expect.any(String), version: null,
      platform: "Linux", status: 200, reachable: true, available: 1, unavailable: 0})
  })
})
