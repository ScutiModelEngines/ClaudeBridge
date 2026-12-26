<script setup lang="ts">
import {computed, inject, ref, watch} from "vue"
import {chooseFolder} from "../dialogs/folder/choose-folder"
import {chooseSandbox, isSandbox, sandboxOf, workspaceOf} from "../dialogs/sandbox/choose-sandbox"
import {useLastCount} from "../lib/last-count"
import {TransportKey} from "../store/types"
import {folderName} from "../thread/recent-chats"
import {useDialogs} from "../ui/dialogs"
import Icon from "../ui/Icon.vue"
import MenuPopover from "../ui/MenuPopover.vue"
import {toastError} from "../ui/toasts"
import {runAction} from "./actions"
import {useActiveSession} from "./useActiveSession"

const props = defineProps<{disabled: boolean}>()
const api = inject(TransportKey)!
const dialogs = useDialogs()
const {store, session} = useActiveSession()

const button = ref<HTMLButtonElement>()
const menu = ref<InstanceType<typeof MenuPopover>>()
const sandboxes = ref<string[]>()
const expected = useLastCount("ssh", () => sandboxes.value?.length, 1)
const working = ref(false)
const settingUp = ref("")
const cwd = computed(() => session.value?.meta.cwd ?? "")
const inSandbox = computed(() => isSandbox(cwd.value))
watch(() => props.disabled, (disabled) => { if (disabled) menu.value?.close() })

async function load() {
  try {
    sandboxes.value = (await api.listSandboxes()).connections.map(({name}) => name)
  } catch (failure) {
    sandboxes.value ??= []
    toastError(failure)
  }
}

// A conversation is stored with its folder, so one that has begun cannot move into or out of a sandbox.
async function use(folder: string) {
  if (folder === cwd.value) return
  if (session.value?.meta.claude_session_id && (inSandbox.value || isSandbox(folder))) dialogs.open("new-session", {folder})
  else {
    if (isSandbox(folder) && !inSandbox.value) await setUp(folder)
    await runAction(store, "patch", () => store.actions.setFolder(folder))
  }
}

// Shows a server that cannot be reached before the chat moves there. The first time installs Claude Code.
async function setUp(folder: string) {
  const sandbox = sandboxOf(folder)
  settingUp.value = sandbox
  try { await api.setUpSandbox(sandbox) } finally { settingUp.value = "" }
}

async function change(choose: () => Promise<string | null>) {
  menu.value?.close()
  if (working.value) return
  const id = store.state.activeId
  working.value = true
  try {
    let folder = await choose()
    if (folder === "") folder = await chooseFolder(api, "")
    if (folder && store.state.activeId === id) await use(folder)
  } catch (failure) {
    toastError(failure)
  } finally {
    working.value = false
  }
}

function onKey(event: KeyboardEvent) {
  if (event.key !== "ArrowDown") return
  event.preventDefault()
  menu.value?.open(button.value)
  menu.value?.focusFirst()
}
</script>

<template>
  <button id="folder-button" ref="button" type="button" popovertarget="folder-menu" :title="cwd ? 'Change folder: ' + cwd : 'Change folder'"
    :disabled="disabled || working" :aria-busy="working" @keydown="onKey">
    <span v-if="working" class="spinner" aria-hidden="true" /><Icon v-else :name="inSandbox ? 'sandbox' : 'folder'" /><span id="folder-label" role="status">{{ settingUp ? `Setting up ${settingUp}` : cwd ? folderName(cwd) : "No folder" }}</span>
  </button>
  <Teleport to="body">
    <MenuPopover id="folder-menu" ref="menu" :anchor="button" aria-label="Folder options" @toggle="$event && load()">
      <button v-if="inSandbox" type="button" @click="change(() => chooseFolder(api, cwd))"><Icon name="folder" />Browse {{ sandboxOf(cwd) }}</button>
      <button type="button" @click="change(() => chooseFolder(api, inSandbox ? '' : cwd))"><Icon name="folder" />Browse this computer</button>
      <hr>
      <template v-if="!sandboxes"><button v-for="n in expected" :key="n" type="button" disabled aria-label="Loading SSH connections"><Icon name="sandbox" /><span class="skeleton-value" /></button></template>
      <button v-for="sandbox in sandboxes" :key="sandbox" type="button" :aria-pressed="cwd === workspaceOf(sandbox)"
        @click="change(async () => workspaceOf(sandbox))"><Icon name="sandbox" />{{ sandbox }}</button>
      <button type="button" @click="change(() => chooseSandbox(cwd))"><Icon name="plus" />{{ (sandboxes?.length ?? expected) ? "SSH connections" : "Add an SSH connection" }}</button>
    </MenuPopover>
  </Teleport>
</template>
