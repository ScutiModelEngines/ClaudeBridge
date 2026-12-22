<script setup lang="ts">
import {computed, inject, ref} from "vue"
import {StoreKey, type Store} from "../store/types"
import {useDialogs} from "../ui/dialogs"
import Icon from "../ui/Icon.vue"
import ContextSection from "./ContextSection.vue"
import PanelAccordion from "./PanelAccordion.vue"

defineProps<{searchOpen?: boolean}>()
const emit = defineEmits<{"search-chat": []}>()
const store = inject(StoreKey) as Store
const dialogs = useDialogs()
const session = computed(() => store.state.activeId === null ? undefined : store.state.byId[store.state.activeId])

const cwd = computed(() => session.value?.meta.cwd ?? "")
const shortCwd = computed(() => {
  const path = cwd.value
  const parts = path.split(/[/\\]+/).filter(Boolean)
  if (!path) return "No folder selected"
  if (parts.length <= 3) return path
  const separator = path.includes("\\") ? "\\" : "/"
  const drive = /^[a-z]:/i.exec(path)?.[0]
  return `${drive ? drive + separator : ""}…${separator}${parts.slice(-2).join(separator)}`
})
function fileCount(key: string) {
  const value = session.value?.context[key]
  return Array.isArray(value) ? `${value.length} ${value.length === 1 ? "file" : "files"}` : "Not reported"
}

const folderBusy = ref(false)
const folderError = ref("")
async function changeFolder() {
  folderBusy.value = true
  folderError.value = ""
  try { await store.actions.setFolder() }
  catch (failure) { folderError.value = failure instanceof Error && failure.message ? failure.message : "Unable to change the folder." }
  folderBusy.value = false
}

// One highlight slides between the tool buttons; a gap keeps it until the pointer leaves.
const indicator = ref<HTMLElement>()
let target: HTMLElement | null = null
function highlight(button: HTMLButtonElement | null) {
  const node = indicator.value
  if (!node || button === target) return
  target = button
  if (!button || button.disabled) return node.classList.remove("visible")
  const showing = node.classList.contains("visible")
  if (!showing) node.style.transition = "none"
  node.style.transform = `translateY(${button.offsetTop}px)`
  node.style.height = `${button.offsetHeight}px`
  if (!showing) {
    node.getBoundingClientRect()
    node.style.transition = ""
  }
  node.classList.add("visible")
}
function onOver(event: PointerEvent) {
  if (event.pointerType === "touch") return
  const button = (event.target as Element).closest("button")
  if (button) highlight(button)
}
</script>

<template>
  <div id="activity" role="tabpanel" aria-labelledby="activity-tab">
    <section class="session-section" aria-label="Session actions">
      <PanelAccordion class="session-tools" section="tools" label="Tools" @toggle="highlight(null)">
        <div class="env-links session-actions" @pointerover="onOver" @pointerleave="highlight(null)">
          <span ref="indicator" class="session-action-indicator" aria-hidden="true" />
          <button type="button" id="chat-search-button" aria-controls="chat-search" :aria-expanded="searchOpen === true"
            :hidden="!session" @click="emit('search-chat')"><Icon name="search" />Search this chat</button>
          <button type="button" id="action-workflow" @click="dialogs.open('workflow')"><Icon name="list" />Task workflow</button>
          <button type="button" data-report="analytics" @click="dialogs.open('info', 'analytics')"><Icon name="chart" />Analytics</button>
          <button type="button" id="share-button" :disabled="!session" @click="dialogs.open('share')"><Icon name="share" />Share session</button>
          <button type="button" id="action-mcp" @click="dialogs.open('mcp')"><Icon name="plug" />MCP servers</button>
          <button type="button" id="action-providers" @click="dialogs.open('connections')"><Icon name="key" />Connections</button>
          <button type="button" id="action-end" :disabled="!session" hidden @click="dialogs.open('end-session')"><Icon name="close" />Close session</button>
        </div>
      </PanelAccordion>
    </section>
    <section class="env-section" aria-labelledby="environment-heading">
      <PanelAccordion section="environment" label="Environment" summary-id="environment-heading">
        <div class="identity">
          <button type="button" class="folder-button row mono small" data-field="folderButton" aria-label="Change folder"
            :disabled="folderBusy || !store.state.activeId" @click="changeFolder">
            <Icon name="folder" />
            <span data-field="folder" :title="cwd">{{ shortCwd }}</span>
          </button>
          <p class="small error" data-field="folderError" role="alert" :hidden="!folderError">{{ folderError }}</p>
          <p class="small muted" data-field="project"></p>
          <p class="small muted">Permission mode: <span data-field="mode">{{ session?.meta.permission_mode || "—" }}</span></p>
        </div>
        <div class="env-links">
          <div class="row"><Icon name="file" />Instructions <span class="small muted end" data-field="instructionCount">{{ fileCount("instructions") }}</span></div>
          <div class="row"><Icon name="file" />Memory <span class="small muted end" data-field="memoryCount">{{ fileCount("memory_files") }}</span></div>
        </div>
      </PanelAccordion>
    </section>
    <ContextSection />
  </div>
</template>
