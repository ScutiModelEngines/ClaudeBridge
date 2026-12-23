<script setup lang="ts">
import {ref} from "vue"
import {useDialogs} from "../ui/dialogs"
import Icon from "../ui/Icon.vue"
import MenuPopover from "../ui/MenuPopover.vue"

// Everything that belongs to the bridge and not to one chat.
const emit = defineEmits<{stop: []; restart: []; update: [progress: HTMLElement]}>()
const dialogs = useDialogs()
const menu = ref<InstanceType<typeof MenuPopover>>()
const button = ref<HTMLButtonElement>()
const label = ref<HTMLElement>()
const open = ref(false)

function run(work: () => void) {
  menu.value?.close()
  button.value?.focus()
  work()
}
function toggle() {
  if (open.value) menu.value?.close()
  else menu.value?.open(button.value)
}
</script>

<template>
  <button ref="button" type="button" id="bridge-menu-button" class="bridge-button" aria-haspopup="true" aria-controls="bridge-menu" :aria-expanded="open"
    @click="toggle"><Icon name="bridge" /><span ref="label">ClaudeBridge</span><Icon name="chevron" extra="bridge-chevron" /></button>
  <MenuPopover id="bridge-menu" ref="menu" anchor="bridge-menu-button" aria-label="ClaudeBridge" @toggle="open = $event">
    <button type="button" @click="run(() => dialogs.open('workflow'))"><Icon name="list" />Task workflow</button>
    <button type="button" @click="run(() => dialogs.open('info', 'analytics'))"><Icon name="chart" />Analytics</button>
    <button type="button" @click="run(() => dialogs.open('mcp'))"><Icon name="plug" />MCP servers</button>
    <button type="button" @click="run(() => dialogs.open('connections'))"><Icon name="key" />Connections</button>
    <button type="button" @click="run(() => dialogs.open('settings'))"><Icon name="gear" />Settings</button>
    <div class="menu-group has-divider">
      <button type="button" class="bridge-update" @click="run(() => emit('update', label!))"><Icon name="update" />Update</button>
      <button type="button" class="bridge-restart" @click="run(() => emit('restart'))"><Icon name="retry" />Restart</button>
      <button type="button" class="bridge-stop" @click="run(() => emit('stop'))"><Icon name="power" />Stop</button>
    </div>
  </MenuPopover>
</template>
