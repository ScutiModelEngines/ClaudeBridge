import {describe, expect, it} from "vitest"
import type {HistoryRow} from "../api/types"
import {chatsInFolder, folderName} from "./recent-chats"

const row = (id: string, cwd: string, modified: number): HistoryRow => ({id, cwd, modified, title: id, provider: "claude", model: "sonnet"})

describe("chatsInFolder", () => {
  const rows = [row("old", "D:\\Work\\App", 1), row("new", "d:/work/app/", 3), row("other", "D:\\Work\\App2", 4), row("open", "D:\\Work\\App", 5)]
  it("keeps the folder's own chats, newest first, without open ones", () => {
    expect(chatsInFolder(rows, "D:\\Work\\App", new Set(["open"])).map(({id}) => id)).toEqual(["new", "old"])
  })
  it("stops at the limit", () => {
    expect(chatsInFolder(rows, "D:\\Work\\App", new Set(), 1).map(({id}) => id)).toEqual(["open"])
  })
})

it("names a folder by its last part", () => {
  expect(["D:\\Work\\App\\", "/home/me/app", "D:\\"].map(folderName)).toEqual(["App", "app", "D:"])
})
