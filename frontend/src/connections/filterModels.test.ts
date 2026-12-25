import {expect, test} from "vitest"
import {filterModels} from "./filterModels"

const options = ["", "openai/gpt-6.2", "openai/gpt-6.2-mini", "qwen/qwen4"].map((value) => ({value, label: value || "Standard", group: 0}))
const values = (query: string) => filterModels(options, query).shown.map(({value}) => value)

test("every word narrows the list, in any case", () => {
  expect(values("")).toHaveLength(4)
  expect(values(" GPT mini ")).toEqual(["openai/gpt-6.2-mini"])
})

test("an unlisted id is offered, a listed one or a phrase is not", () => {
  expect(filterModels(options, "my/model")).toEqual({shown: [], more: 0, typed: "my/model"})
  expect(filterModels(options, "openai/gpt-6.2").typed).toBe("")
  expect(filterModels(options, "gpt mini").typed).toBe("")
})

test("a long list is cut and says how much is left", () => {
  const long = Array.from({length: 130}, (_, index) => ({value: `m-${index}`, label: `m-${index}`, group: 0}))
  expect(filterModels(long, "m")).toMatchObject({more: 30})
})
