import type {ProviderRow} from "../../api/types"
import type {Choice} from "../../lib/choices"
import {effortMark, effortOptions, titleCase} from "../../lib/labels"

// The first option follows the session: it keeps the session's provider at start time.
export function sessionChoice(providers: readonly ProviderRow[], sessionProvider: string): Choice {
  const own = providers.find(({id}) => id === sessionProvider)?.label ?? (sessionProvider || "session")
  return {value: "", label: `Same as session (${own})`, group: -1}
}

export const effortChoices = (): Choice[] => [
  {value: "", label: "Same as session"},
  ...effortOptions.map((value) => ({value, label: titleCase(value), mark: effortMark(value)})),
]
