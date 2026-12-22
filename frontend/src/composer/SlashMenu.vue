<script setup lang="ts">
import {computed, ref} from "vue"
import MenuPopover from "../ui/MenuPopover.vue"
import type {SlashCommand} from "./useSlash"

const props = defineProps<{commands: SlashCommand[]; active?: string; anchor?: HTMLElement}>()
const emit = defineEmits<{
  pick: [command: string]
  activate: [command: string]
  key: [event: KeyboardEvent]
  toggle: [open: boolean]
}>()
const popover = ref<InstanceType<typeof MenuPopover>>()
const items = new Map<string, HTMLButtonElement>()

const groups = computed(() => {
  const built = props.commands.filter((entry) => !entry.skill)
  const skills = props.commands.filter((entry) => entry.skill)
  return [
    {id: "slash-commands", label: "Commands", entries: built, divider: false},
    {id: "slash-skills", label: "Skills", entries: skills, divider: built.length > 0 && skills.length > 0},
  ]
})

function keep(command: string, element: unknown) {
  if (element) items.set(command, element as HTMLButtonElement)
  else items.delete(command)
}
function hover(event: PointerEvent, command: string) {
  if (event.pointerType !== "touch") emit("activate", command)
}

defineExpose({
  open: (source?: HTMLElement) => popover.value?.open(source),
  close: () => popover.value?.close(),
  focus: (command: string) => items.get(command)?.focus(),
})
</script>

<template>
  <MenuPopover id="slash-menu" ref="popover" :anchor="anchor" fit managed-keyboard aria-label="Slash commands"
    @toggle="emit('toggle', $event)" @keydown="emit('key', $event)">
    <div v-for="group in groups" :id="group.id" :key="group.id" class="menu-group" :class="{'has-divider': group.divider}"
      role="group" :aria-labelledby="group.id + '-label'" :hidden="!group.entries.length">
      <div :id="group.id + '-label'" class="menu-label">{{ group.label }}</div>
      <button v-for="entry in group.entries" :key="entry.command" :ref="(element) => keep(entry.command, element)"
        type="button" :data-command="entry.command" :data-active="entry.command === active ? '' : undefined"
        @click="emit('pick', entry.command)" @focus="emit('activate', entry.command)" @pointerover="hover($event, entry.command)">
        <span class="slash-name">{{ entry.command }}</span><span class="slash-desc muted">{{ entry.description }}</span>
      </button>
    </div>
  </MenuPopover>
</template>
