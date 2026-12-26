import {expect, it} from "vitest"
import type {HistoryRow, SessionRow} from "../api/types"
import {awaitedFolders, chatFolders, isFork, matchingFolders, removalText} from "./chat-list"

const open = (id: string, cwd: string, claude: string | null = null) => ({id, cwd, title: id, provider: "codex", claude_session_id: claude}) as SessionRow
const saved = (id: string, cwd: string, modified: number): HistoryRow => ({id, cwd, modified, title: id, provider: "claude", model: "sonnet"})
const shape = (folders: ReturnType<typeof chatFolders>) => folders.map(({cwd, open, saved}) => [cwd, open.map(({id}) => id), saved.map(({id}) => id)])

const sessions = [open("a", "D:\\Work\\App", "s-a"), open("b", "D:\\Work\\Hub")]
const history = [saved("old", "d:/work/app/", 1), saved("s-a", "D:\\Work\\App", 9), saved("new", "D:\\Work\\App", 3), saved("far", "D:\\Other", 5)]

it("puts closed chats under the same folder as open ones, newest first, without those already open", () => {
  expect(shape(chatFolders(sessions, history, []))).toEqual([
    ["D:\\Work\\App", ["a"], ["new", "old"]], ["D:\\Work\\Hub", ["b"], []], ["D:\\Other", [], ["far"]]])
})

it("lists a fork right after its parent, also in a search, and keeps it when the parent is closed", () => {
  const fork = (id: string, parent_id: string) => ({...open(id, "D:\\Work\\App"), parent_id})
  const folders = chatFolders([fork("fork-2", "fork"), open("a", "D:\\Work\\App"), open("z", "D:\\Work\\App"), fork("fork", "a"), fork("alone", "gone")], [], [])
  const rows = folders[0]!.open
  expect(rows.map(({id}) => id)).toEqual(["a", "fork", "fork-2", "z", "alone"])
  expect(rows.filter((row) => isFork(row, rows)).map(({id}) => id)).toEqual(["fork", "fork-2"])
  expect(shape(matchingFolders(folders, "fork", String))).toEqual([["D:\\Work\\App", ["fork", "fork-2"], []]])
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

it("keeps the places of last time while the closed chats load", () => {
  const known = chatFolders([{id: "a", cwd: "C:\\New"}, {id: "b", cwd: "C:\\Old"}] as SessionRow[], [], [])
  const shapes = [{cwd: "C:\\Gone", saved: 0, older: 0}, {cwd: "C:\\Closed", saved: 2, older: 5}, {cwd: "c:/old", saved: 1, older: 0}]
  expect(awaitedFolders(known, shapes).map(({cwd, open, awaited, older}) => [cwd, open.length, awaited, older]))
    .toEqual([["C:\\Closed", 0, 2, 5], ["c:/old", 1, 1, 0], ["C:\\New", 1, 0, 0]])
})
