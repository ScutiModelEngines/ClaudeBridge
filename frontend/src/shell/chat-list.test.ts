import {expect, it} from "vitest"
import type {HistoryRow, SessionRow} from "../api/types"
import {chatFolders, matchingFolders, removalText} from "./chat-list"

const open = (id: string, cwd: string, claude: string | null = null) => ({id, cwd, title: id, provider: "codex", claude_session_id: claude}) as SessionRow
const saved = (id: string, cwd: string, modified: number): HistoryRow => ({id, cwd, modified, title: id, provider: "claude", model: "sonnet"})
const shape = (folders: ReturnType<typeof chatFolders>) => folders.map(({cwd, open, saved}) => [cwd, open.map(({id}) => id), saved.map(({id}) => id)])
const threads = (folders: ReturnType<typeof chatFolders>) => folders.flatMap(({threads}) => [...threads.entries()].map(([p, children]) => [p, children.map(({id}) => id)]))

const sessions = [open("a", "D:\\Work\\App", "s-a"), open("b", "D:\\Work\\Hub"), {...open("c", "D:\\Work\\App"), parent_id: "a"}]
const history = [saved("old", "d:/work/app/", 1), saved("s-a", "D:\\Work\\App", 9), saved("new", "D:\\Work\\App", 3), saved("far", "D:\\Other", 5)]

it("puts closed chats under the same folder as open ones, newest first, without those already open", () => {
  expect(shape(chatFolders(sessions, history, []))).toEqual([
    ["D:\\Work\\App", ["a"], ["new", "old"]], ["D:\\Work\\Hub", ["b"], []], ["D:\\Other", [], ["far"]]])
})

it("nests child sessions under their parent as threads and keeps them out of top-level open", () => {
  const folders = chatFolders(sessions, history, [])
  expect(threads(folders)).toEqual([["a", ["c"]]])
  expect(shape(folders)).toEqual([
    ["D:\\Work\\App", ["a"], ["new", "old"]], ["D:\\Work\\Hub", ["b"], []], ["D:\\Other", [], ["far"]]])
})

it("follows the folder order the user dragged", () => {
  expect(chatFolders(sessions, history, ["D:\\Other", "D:\\Work\\Hub"]).map(({cwd}) => cwd)).toEqual(["D:\\Other", "D:\\Work\\Hub", "D:\\Work\\App"])
})

it("says which picked chats are deleted and which only close", () => {
  expect(removalText(2, 0).title).toBe("Close 2 chats?")
  expect(removalText(0, 3)).toEqual({title: "Delete 3 conversations?", text: "They move to the Recycle Bin.", label: "Delete"})
  expect(removalText(1, 3)).toMatchObject({title: "Delete 3 and close 1?", label: "Delete and close"})
})

it("finds chats by title, folder and provider, and drops empty folders", () => {
  const folders = chatFolders(sessions, history, [])
  const find = (text: string) => shape(matchingFolders(folders, text, (id) => id === "codex" ? "Codex" : "Claude"))
  expect(find("other")).toEqual([["D:\\Other", [], ["far"]]])
  expect(find("CODEX").map(([cwd]) => cwd)).toEqual(["D:\\Work\\App", "D:\\Work\\Hub"])
  expect(find("nothing")).toEqual([])
})
