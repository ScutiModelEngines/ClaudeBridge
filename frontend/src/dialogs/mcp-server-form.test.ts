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
