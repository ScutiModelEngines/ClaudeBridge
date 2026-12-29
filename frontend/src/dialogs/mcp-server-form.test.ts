import {mount} from "@vue/test-utils"
import {expect, test} from "vitest"
import McpServerForm from "./McpServerForm.vue"

test("a command server sends one argument per line and keeps a saved value by sending it empty", async () => {
  const form = mount(McpServerForm, {props: {busy: false, entry: {id: "notes", group: "own", name: "notes", description: "", enabled: true, ready: true, problem: null,
    kind: "command", command: "npx", args: ["-y", "a b"], secrets: ["TOKEN"]}}})
  await form.get("textarea").setValue("-y\n\n a b \n--all")
  await form.get("form").trigger("submit")
  expect(form.emitted("save")).toEqual([["notes", {kind: "command", command: "npx", args: ["-y", "a b", "--all"], secrets: {TOKEN: ""}}]])
})

test("a new URL server sends its headers", async () => {
  const form = mount(McpServerForm, {props: {busy: false}})
  const button = (text: string) => form.findAll("button").find((each) => each.text() === text)!
  await button("URL").trigger("click")
  await button("Add header").trigger("click")
  await form.get("[name=name]").setValue("web")
  await form.get("[name=url]").setValue("https://example.test/mcp")
  await form.get(".mcp-secret label input").setValue("Authorization")
  await form.get("input[type=password]").setValue("Bearer k")
  await form.get("form").trigger("submit")
  expect(form.emitted("save")).toEqual([["web", {kind: "http", url: "https://example.test/mcp", secrets: {Authorization: "Bearer k"}}]])
})

test("several accounts are sent with their values and strategy", async () => {
  const form = mount(McpServerForm, {props: {busy: false, entry: {id: "gh", group: "own", name: "gh", description: "", enabled: true, ready: true, problem: null,
    kind: "http", url: "https://example.test/mcp", strategy: "round-robin",
    accounts: [{name: "Work", secrets: ["Authorization"]}, {name: "Home", secrets: ["Authorization"]}]}}})
  await form.findAll("input[type=password]")[0].setValue("Bearer one")
  await form.get("form").trigger("submit")
  expect(form.emitted("save")).toEqual([["gh", {kind: "http", url: "https://example.test/mcp", strategy: "round-robin",
    accounts: [{name: "Work", secrets: {Authorization: "Bearer one"}}, {name: "Home", secrets: {Authorization: ""}}]}]])
})

test("a marketplace prefill fills the name, command and secret names", async () => {
  const form = mount(McpServerForm, {props: {busy: false, prefill: {name: "notes-mcp", repo: "example/notes-mcp",
    repo_url: "https://github.com/example/notes-mcp", fields: {kind: "command", command: "npx", args: ["-y", "notes-mcp"], secrets: {NOTES_TOKEN: ""}}}}})
  expect((form.get("[name=name]").element as HTMLInputElement).value).toBe("notes-mcp")
  expect((form.get("[name=command]").element as HTMLInputElement).value).toBe("npx")
  await form.get("input[type=password]").setValue("secret")
  await form.get("form").trigger("submit")
  expect(form.emitted("save")).toEqual([["notes-mcp", {kind: "command", command: "npx", args: ["-y", "notes-mcp"], secrets: {NOTES_TOKEN: "secret"}}]])
})
