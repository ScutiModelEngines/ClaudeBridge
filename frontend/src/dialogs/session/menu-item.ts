export type Command = [label: string, run: () => unknown, disabled?: boolean]
export type MenuItem = Command | {label: string; run: () => unknown; disabled?: boolean}

export const toCommand = (item: MenuItem): Command => Array.isArray(item) ? item : [item.label, item.run, item.disabled]

export function orderActions(keys: readonly string[], source: string,
  move: (source: string, target: string, side: "before" | "after") => void): Command[] {
  const index = keys.indexOf(source)
  if (index < 0) return []
  const before = keys[index - 1]
  const after = keys[index + 1]
  return [
    ...(before === undefined ? [] : [["Move earlier", () => move(source, before, "before")] as Command]),
    ...(after === undefined ? [] : [["Move later", () => move(source, after, "after")] as Command]),
  ]
}
