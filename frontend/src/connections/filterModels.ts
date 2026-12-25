import type {ModelOption} from "./useTiers"

const LIMIT = 100 // OpenRouter and FreeRouter list hundreds

/** The options that match every typed word, and the typed id itself when no option has it. */
export function filterModels(options: readonly ModelOption[], query: string) {
  const text = query.trim()
  const words = text.toLowerCase().split(/\s+/)
  const matches = options.filter(({label, value}) => words.every((word) => `${label} ${value}`.toLowerCase().includes(word)))
  const typed = text && !/\s/.test(text) && !options.some(({value}) => value === text) ? text : ""
  return {shown: matches.slice(0, LIMIT), more: Math.max(0, matches.length - LIMIT), typed}
}
