<script setup lang="ts">
import {inject, nextTick, onBeforeUnmount, onMounted, ref, shallowRef} from "vue"
import type {Store} from "../store/types"
import {StoreKey} from "../store/types"
import MenuPopover from "../ui/MenuPopover.vue"
import {contextCommands} from "../dialogs/session/context-commands"
import {toCommand, type Command, type MenuItem} from "../dialogs/session/menu-item"
import {taskNote} from "../dialogs/session/task-note"
import {wireActions} from "../dialogs/session/wire-actions"

const store = inject(StoreKey) as Store
const menu = ref<InstanceType<typeof MenuPopover>>()
// Inside an open modal dialog the menu must be its child, or it is inert.
const host = shallowRef<Element | string>("body")
const anchor = shallowRef<HTMLElement>()
const point = ref<{x: number; y: number}>()
const commands = shallowRef<Command[]>([])

function anchorFor(node: HTMLElement): HTMLElement {
  const part = (selector: string) => node.querySelector<HTMLElement>(selector) ?? node
  if (node.matches(".tab")) return part(".tab-select")
  if (node.matches(".tab-stack")) return part(".tab-handle, .tab-select")
  if (node.matches(".tab-list, .tabs")) return document.getElementById("tab-new") ?? node
  if (node.matches(".chat-name-bar")) {
    const save = document.getElementById("chat-save")
    return (save && !save.hidden ? save : document.getElementById("chat-rename")) ?? node
  }
  if (node.matches(".composer")) return document.getElementById("prompt") ?? node
  return node
}

async function show(target: Element, node: HTMLElement, list: Command[], at?: {x: number; y: number}) {
  menu.value?.close()
  const source = anchorFor(node)
  const rect = source.getBoundingClientRect()
  const link = target.closest<HTMLAnchorElement>("a[href]")
  commands.value = link
    ? [["Open in browser", () => window.open(link.href, "_blank", "noopener,noreferrer")], ...list] : list
  anchor.value = source
  point.value = at ?? {x: rect.left, y: rect.bottom}
  host.value = source.closest("dialog[open]") ?? "body"
  await nextTick()
  menu.value?.open(source)
  menu.value?.focusFirst()
}

const pointOf = (event: MouseEvent | KeyboardEvent) => "clientX" in event && (event.clientX || event.clientY)
  ? {x: event.clientX, y: event.clientY} : undefined

// A component calls this from its own contextmenu (or Shift+F10) handler with its items.
function open(event: MouseEvent | KeyboardEvent, items: readonly MenuItem[]) {
  const target = event.target
  if (!(target instanceof Element) || !items.length) return
  event.preventDefault()
  const node = target.closest<HTMLElement>(".tab, .tab-stack, .tab-handle, .session-row, .row-group") ?? target as HTMLElement
  void show(target, node, items.map(toCommand), pointOf(event))
}

function fallback(event: MouseEvent | KeyboardEvent) {
  if (event.defaultPrevented || !(event.target instanceof Element)) return
  const found = contextCommands(event.target, store)
  if (!found || (!found.commands.length && !event.target.closest("a[href]"))) return
  event.preventDefault()
  void show(event.target, found.anchor, found.commands, pointOf(event))
}
function onKeydown(event: KeyboardEvent) {
  if (event.key === "ContextMenu" || (event.shiftKey && event.key === "F10")) fallback(event)
}

async function run([, work]: Command) {
  menu.value?.close()
  anchor.value?.focus({preventScroll: true})
  try {
    await work()
  } catch (failure) {
    taskNote(failure instanceof Error ? failure.message : String(failure))
  }
}

let unwire: (() => void) | undefined
onMounted(() => {
  unwire = wireActions()
  document.addEventListener("contextmenu", fallback)
  document.addEventListener("keydown", onKeydown)
})
onBeforeUnmount(() => {
  unwire?.()
  document.removeEventListener("contextmenu", fallback)
  document.removeEventListener("keydown", onKeydown)
})

defineExpose({open})
</script>

<template>
  <Teleport :to="host">
    <MenuPopover id="context-menu" ref="menu" :anchor="anchor" :point="point" aria-label="Context actions">
      <button v-for="command in commands" :key="command[0]" type="button" :disabled="command[2]" @click="run(command)">{{ command[0] }}</button>
    </MenuPopover>
  </Teleport>
</template>
