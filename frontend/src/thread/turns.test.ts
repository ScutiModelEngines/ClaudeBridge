import {expect, test} from "vitest"
import type {SessionMessage, SessionState} from "../store/types"
import {buildHistory} from "./history-model"
import {reuse} from "./stable"
import {groupTurns} from "./turns"

const text = (value: string) => ({type: "text", text: value})
const tool = (id: string, command: string) => ({type: "tool_use", id, name: "Bash", input: {command}})
const message = (message_id: string, role: string, blocks: unknown[], extra = {}) =>
  ({message_id, role, blocks, ...extra}) as unknown as SessionMessage
const turns = (messages: SessionMessage[], busy = false) => groupTurns(buildHistory(
  {messages, tools: new Map()} as unknown as SessionState, {busy, done: !busy, editingId: undefined}).items)

const question = message("u", "user", [text("Fix it")])
const note = message("a", "assistant", [text("Looking."), tool("t1", "ls")])
const calls = message("b", "assistant", [{type: "thinking", thinking: "Hm"}, tool("t2", "pwd"), tool("t3", "pwd")])
const reply = message("c", "assistant", [text("Fixed.")], {done: {duration_s: 9}})

test("A finished turn keeps the reply as the answer and lists notes, thinking and steps beside it", () => {
  const [turn, ...more] = turns([question, note, calls, reply])
  expect(more).toEqual([])
  expect(turn).toMatchObject({key: "u", ask: {key: "u"}, steps: 3, done: [{duration_s: 9}]})
  expect(turn.answer.map(({key}) => key)).toEqual(["c"])
  expect(turn.work.map(({kind}) => kind)).toEqual(["message", "card", "card", "thinking"])
})

test("A running turn shows its notes as the answer and its steps beside them", () => {
  const [turn] = turns([question, note, calls], true)
  expect(turn.answer).toMatchObject([{key: "a", parts: [{kind: "text"}]}])
  expect(turn.work.filter(({kind}) => kind === "card")).toHaveLength(2)
})

test("A turn without steps has no work column, and replies before the first question still show", () => {
  const [first, second] = turns([reply, question, message("d", "assistant", [{type: "thinking", thinking: "Hm"}, text("Hi")])])
  expect(first).toMatchObject({key: "start", work: [], answer: [{key: "c"}]})
  expect(first.ask).toBeUndefined()
  expect(second).toMatchObject({work: [], steps: 0})
  expect(second.answer.map(({kind}) => kind)).toEqual(["fold", "message"])
})

test("A new delta draws only the turn it belongs to again", () => {
  const live = (value: string) => [question, note, calls, reply, message("u2", "user", [text("More")]), message("e", "assistant", [text(value)])]
  const before = turns(live("T"), true)
  const after = reuse(before, turns(live("Tw"), true))
  expect(after.map((turn, index) => turn === before[index])).toEqual([true, false])
})
