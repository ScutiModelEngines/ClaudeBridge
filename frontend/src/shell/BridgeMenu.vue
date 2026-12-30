<script setup lang="ts">
import {inject, ref} from "vue"
import {cache} from "../dialogs/session/new-session"
import {TransportKey} from "../store/types"
import {useDialogs} from "../ui/dialogs"
import {clearPromptLibraryOnSignOut} from "../composer/usePromptLibrary"
import {clearAlertSettingsMemory} from "../app/alert-settings"
import {clearAlertsOnSignOut} from "../app/alerts"
import {clearShortcutMemory} from "./shortcuts"
import Icon from "../ui/Icon.vue"
import MenuPopover from "../ui/MenuPopover.vue"
import {toastError} from "../ui/toasts"
import {workspaceActions} from "./workspace-actions"

const emit = defineEmits<{stop: []; restart: []; update: [progress: HTMLElement]}>()
const api = inject(TransportKey)!
const dialogs = useDialogs()
const menu = ref<InstanceType<typeof MenuPopover>>()
const button = ref<HTMLButtonElement>()
const label = ref<HTMLElement>()
const open = ref(false)
const server = ref(false)

function run(work: () => void) {
  menu.value?.close()
  button.value?.focus()
  work()
}
function toggle() {
  if (open.value) menu.value?.close()
  else {
    server.value = cache.defaults?.server === true
    menu.value?.open(button.value)
  }
}
async function signOut() {
  try {
    await api.signOut()
    clearPromptLibraryOnSignOut()
    clearAlertSettingsMemory()
    clearAlertsOnSignOut()
    clearShortcutMemory()
    location.reload()
  } catch (failure) {
    toastError(failure)
  }
}
</script>

<template>
  <button ref="button" type="button" id="bridge-menu-button" class="bridge-button" aria-haspopup="true" aria-controls="bridge-menu" :aria-expanded="open"
    @click="toggle"><Icon name="bridge" /><span ref="label">ClaudeBridge</span><Icon name="chevron" extra="bridge-chevron" /></button>
  <MenuPopover id="bridge-menu" ref="menu" anchor="bridge-menu-button" aria-label="ClaudeBridge" @toggle="open = $event">
    <button v-for="action in workspaceActions" :key="action.id" type="button" @click="run(action.run)">
      <Icon :name="action.icon" />{{ action.label }}
    </button>
    <button type="button" @click="run(() => dialogs.open('workflow'))"><Icon name="list" />Task workflow</button>
    <button type="button" @click="run(() => dialogs.open('info', 'analytics'))"><Icon name="chart" />Analytics</button>
    <button type="button" @click="run(() => dialogs.open('mcp'))"><Icon name="plug" />MCP servers</button>
    <button type="button" @click="run(() => dialogs.open('connections'))"><Icon name="key" />Connections</button>
    <button type="button" @click="run(() => dialogs.open('sandbox'))"><Icon name="terminal" />SSH connections</button>
    <button type="button" @click="run(() => dialogs.open('settings'))"><Icon name="gear" />Settings</button>
    <div v-if="server" class="menu-group has-divider">
      <button type="button" @click="run(() => dialogs.open('password'))"><Icon name="edit" />Change password</button>
      <button type="button" @click="run(signOut)"><Icon name="external" />Sign out</button>
    </div>
    <div class="menu-group has-divider">
      <button type="button" class="bridge-update" @click="run(() => emit('update', label!))"><Icon name="update" />Update</button>
      <button type="button" class="bridge-restart" @click="run(() => emit('restart'))"><Icon name="retry" />Restart</button>
      <button type="button" class="bridge-stop" @click="run(() => emit('stop'))"><Icon name="power" />Stop</button>
    </div>
  </MenuPopover>
</template>
