import {computed, inject, nextTick, ref, watch} from "vue"
import {TransportKey} from "../store/types"

export interface SlashCommand {command: string; description: string; skill?: boolean}
export interface SlashMenuHandle {
  open: (source?: HTMLElement) => void
  close: () => void
  focus: (command: string) => void
}

const builtIns: SlashCommand[] = [
  {command: "/help", description: "Show commands"},
  {command: "/context", description: "Show context usage"},
  {command: "/compact", description: "Summarize conversation"},
  {command: "/review", description: "Review session changes"},
]

export function useSlash(cwd: () => string) {
  const transport = inject(TransportKey)!
  const commands = ref<SlashCommand[]>([...builtIns])
  const filter = ref("/")
  const opened = ref(false)
  const active = ref<string>()
  const menu = ref<SlashMenuHandle>()
  const visible = computed(() => commands.value.filter(({command}) =>
    command.toLowerCase().startsWith(filter.value.toLowerCase())))

  watch(cwd, async (folder) => {
    try {
      for (const skill of await transport.listSkills(folder) ?? []) {
        const name = typeof skill?.name === "string" ? skill.name : ""
        if (!/^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$/.test(name)) continue
        const command = "/" + name
        if (commands.value.some((entry) => entry.command === command)) continue
        commands.value.push({command, description: skill.description || "Skill", skill: true})
      }
    } catch { /* keep the built-in commands */ }
  }, {immediate: true})

  function close() {
    opened.value = false
    active.value = undefined
    menu.value?.close()
  }
  async function show(typed: string, source: HTMLElement | undefined, moveFocus: boolean) {
    filter.value = typed
    const first = visible.value[0]?.command
    if (!first) return close()
    opened.value = true
    active.value = first
    await nextTick()
    if (!opened.value) return
    menu.value?.open(source)
    if (moveFocus) menu.value?.focus(first)
  }
  function move(step: number) {
    const list = visible.value
    if (!list.length) return
    const index = list.findIndex(({command}) => command === active.value)
    const next = list[index < 0 ? (step > 0 ? 0 : list.length - 1) : (index + step + list.length) % list.length]
    active.value = next.command
    menu.value?.focus(next.command)
  }
  // The command that completes what is typed at the end of the box, or null.
  function suggest(text: string, caret: number | null) {
    if (!opened.value || caret === null || caret !== text.length) return null
    let start = text.length
    let typed = ""
    if (!/^[ \t]*$/.test(text)) {
      if (!/^[ \t]*\/[\w:-]*$/.test(text)) return null
      typed = text.slice(text.lastIndexOf("/"))
      start = text.length - typed.length
    }
    const prefix = typed.toLowerCase()
    const matches = visible.value.filter(({command}) => command.toLowerCase().startsWith(prefix))
    const match = matches.find(({command}) => command === active.value) ?? matches[0]
    if (!match || match.command.length <= typed.length) return null
    return {start, end: caret, text: match.command, suffix: match.command.slice(typed.length)}
  }
  return {menu, visible, opened, active, show, close, move, suggest}
}
