import {expect, test} from "vitest"
import type {SessionMessage, SessionState, ToolRecord} from "../store/types"
import {buildHistory, type HistoryFlags} from "./history-model"
import {markdownHtml} from "./markdown-html"
import {reuse} from "./stable"
import {tokensLabel, turnSummary} from "./turn-summary"

const say = (message_id: string, role: string, text: string): SessionMessage => ({message_id, role, blocks: [{type: "text", text}]})
const call = (message_id: string, id: string, name: string, input: unknown): SessionMessage =>
  ({message_id, role: "assistant", blocks: [{type: "tool_use", id, name, input} as never]})
function history(messages: SessionMessage[], flags: Partial<HistoryFlags> = {}, tools: [string, ToolRecord][] = []) {
  return buildHistory({messages, tools: new Map(tools)} as unknown as SessionState, {busy: false, done: true, editingId: undefined, ...flags}).items
}
const turn = [say("u", "user", "Fix it"), call("a", "t1", "Bash", {command: "ls"}), call("b", "t2", "Read", {file_path: "x"}),
  say("c", "assistant", "Fixed.")]

test("A finished turn folds its tool calls and keeps the closing reply visible", () => {
  const items = history(turn)
  expect(items.map(({kind}) => kind)).toEqual(["message", "fold", "message"])
  expect(items[1]).toMatchObject({label: "Ran a command, read a file"})
  expect(items[2]).toMatchObject({key: "c", closing: true})
})

test("Identical calls of one message share one card with a count", () => {
  const blocks = ["t1", "t2"].map((id) => ({type: "tool_use", id, name: "Bash", input: {command: "ls"}}) as never)
  const [, fold] = history([turn[0], {message_id: "a", role: "assistant", blocks}])
  expect(fold).toMatchObject({kind: "fold", children: [{kind: "card", repeat: 2}]})
})

test("A generated file stays outside the closed fold", () => {
  const items = history(turn, {}, [["t1", {name: "Bash", complete: true, media: {file: "a.png"}}]])
  expect(items.map(({kind}) => kind)).toEqual(["message", "fold", "media", "message"])
})

test("A new delta keeps every unchanged node, so only the changed message is drawn again", () => {
  const messages = [say("u", "user", "Hi"), say("a", "assistant", "One"), say("u2", "user", "More"), say("b", "assistant", "Tw")]
  const before = history(messages, {busy: true, done: false})
  const after = reuse(before, history([...messages.slice(0, 3), say("b", "assistant", "Two")], {busy: true, done: false}))
  expect(after.map((item, index) => item === before[index])).toEqual([true, true, true, false])
})

test("Model text cannot add HTML, and local links go to the session file API", () => {
  const html = markdownHtml('<img src=x onerror=alert(1)>\n\n[a](javascript:alert(1)) [b](out/r%20"x.txt) [c](https://example.com)', "s 1", false)
  const body = document.createElement("div")
  body.innerHTML = html
  expect(body.querySelector("img")).toBe(null)
  expect([...body.querySelectorAll("a")].map((link) => link.getAttribute("href"))).toEqual([
    expect.stringMatching(/sessions\/s%201\/file\?path=out%2Fr%20%22x\.txt$/), "https://example.com"])
})

test("Artifacts and files of the session get a place in the answer; other pictures are never fetched", () => {
  const text = "```svg artifact A \"map\"\n<svg onload=x()></svg>\n```\n```html\n<b>code</b>\n```\n"
    + "![Chart](out/chart.png) ![Web](https://example.com/a.png) ![Data](notes.csv)"
  const body = document.createElement("div")
  body.innerHTML = markdownHtml(text, "s1", false)
  const [artifact, chart, ...rest] = [...body.querySelectorAll<HTMLElement>(".show-slot")].map(({dataset}) => ({...dataset}))
  expect(artifact).toEqual({code: "<svg onload=x()></svg>\n", title: 'A "map"'})
  expect(chart).toMatchObject({title: "Chart", path: "out/chart.png", href: expect.stringMatching(/sessions\/s1\/file\?path=out%2Fchart\.png$/)})
  expect(rest).toEqual([])
  expect(body.querySelector("svg, img")).toBe(null)
  expect(body.textContent).toContain("<b>code</b>")
  expect(body.textContent).toContain("Web Data")
  expect(markdownHtml(text, "s1", true)).not.toContain("show-slot") // still streaming
})

test("The closing line names each routed model by its short name and gives one model's speed inline", () => {
  const base = {duration_s: 56, provider: "freemodels", model: "sonnet"}
  const routed = turnSummary({...base, speeds: [{model: "x", tokens_per_s: 9}], worked: [
    {source: "OmniRoute", model: "xkiro/qwen/qwen3-omni-flash:free", tokens_per_s: 99.2, samples: 1, input_tokens: 1_200_000, output_tokens: 8_400},
    {source: "Groq", model: "plain", tokens_per_s: null, samples: 0}]}, [])
  expect(routed).toMatchObject({time: "56s", rate: "", answered: [
    {name: "qwen3-omni-flash:free", full: "OmniRoute · xkiro/qwen/qwen3-omni-flash:free", source: "OmniRoute", rate: "99 tok/s", tokens: "1.2M in, 8.4k out"},
    {name: "plain", source: "Groq", rate: "", tokens: ""}]})
  expect(turnSummary({...base, speeds: [{model: "x", tokens_per_s: 41}]}, [])).toMatchObject({rate: "41 tok/s", answered: []})
  expect(turnSummary({...base, speeds: [{model: "x", tokens_per_s: 41, estimated: true}]}, [])).toMatchObject({rate: "~41 tok/s"})
  expect(turnSummary({...base, speeds: [{model: "x", tokens_per_s: 80, min: 42.4, max: 190}]}, []))
    .toMatchObject({rate: "80 tok/s (min 42, max 190)"})
  const direct = {...base, provider: "claude", model: "claude-a"} // the tag names the model, so the facts do not
  expect(turnSummary({...direct, speeds: [{model: "claude-a", tokens_per_s: 108}]}, []))
    .toMatchObject({model: "", rate: "", answered: [{name: "claude-a", rate: "108 tok/s"}]})
  expect(turnSummary({...direct, tokens: 48_200}, []).tokens).toBe("48k tokens")
  expect(turnSummary({...direct, tokens: 48_200, tokens_output: 1_900}, []).tokens).toBe("48k tokens (46k in, 1.9k out)")
  expect(turnSummary(direct, []).tokens).toBe("") // a line saved before tokens were counted
  expect(tokensLabel([{tokens: 900_000}, {tokens: 340_000}])).toBe("1.2M tokens")
  expect(turnSummary({...direct, speeds: []}, [])).toMatchObject({model: "", answered: [{name: "claude-a", rate: ""}]})
})
