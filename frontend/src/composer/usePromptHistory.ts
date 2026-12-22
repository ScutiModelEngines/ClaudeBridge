import {computed, ref, type Ref} from "vue"
import type {SessionMessage} from "../store/types"

function requestText(message: SessionMessage): string {
  const blocks = message.blocks ?? []
  const attached = blocks.some((block) => block?.type === "attachment")
  return blocks.filter((block) => block?.type === "text")
    .map((block) => attached ? String(block.text ?? "").replace(/(?:^|\n\n)\[Attached: [^\n]*\]$/, "") : block.text ?? "")
    .join("\n\n")
}

// Arrow up in an empty box walks back through the session's earlier requests.
export function usePromptHistory(messages: Ref<SessionMessage[] | undefined>) {
  const position = ref<{index: number; draft: string} | null>(null)
  const entries = computed(() => (messages.value ?? []).filter((message) => message.role === "user")
    .map(requestText).filter((text) => text.trim() !== ""))
  const indicator = computed(() => {
    const count = entries.value.length
    if (!position.value || !count) return null
    const index = Math.max(0, Math.min(position.value.index, count - 1))
    const older = index
    const newer = count - 1 - index
    return {text: `History ${index + 1} / ${count}`, title: `${older} older · ${newer} newer`,
      label: `History message ${index + 1} of ${count}, ${older} older, ${newer} newer`}
  })
  function reset() {
    position.value = null
  }
  // Returns the text to show, or null when the key should keep its normal meaning.
  function walk(key: "ArrowUp" | "ArrowDown", current: string): {text: string | null} | null {
    const list = entries.value
    let at = position.value
    if (key === "ArrowUp") {
      if (!at) {
        if (current !== "" || !list.length) return null
        at = {index: list.length, draft: current}
      }
      if (at.index === 0) return {text: null}
      position.value = {...at, index: at.index - 1}
      return {text: list[at.index - 1]}
    }
    if (!at) return null
    if (at.index >= list.length - 1) {
      position.value = null
      return {text: at.draft}
    }
    position.value = {...at, index: at.index + 1}
    return {text: list[at.index + 1]}
  }
  return {indicator, reset, walk}
}
