<script setup lang="ts">
import {computed, nextTick, onMounted, onUnmounted, ref, watch} from "vue"
import {emptyTable} from "../lib/prompt-table"
import {useDialogs} from "../ui/dialogs"
import Icon from "../ui/Icon.vue"
import MenuPopover from "../ui/MenuPopover.vue"
import {narrow} from "../ui/narrow"
import {actionPending, rewindDone, runAction} from "./actions"
import AttachmentTiles from "./AttachmentTiles.vue"
import PromptEditor from "./PromptEditor.vue"
import {reports} from "./reports"
import SlashMenu from "./SlashMenu.vue"
import TableMenu from "./TableMenu.vue"
import PromptLibraryDialog from "./PromptLibraryDialog.vue"
import {insertPrompt} from "./prompt-insert"
import {clearSelection, saveSelection} from "./prompt-selection"
import {useActiveSession} from "./useActiveSession"
import {useAttachments} from "./useAttachments"
import {useMessageText, type Draft} from "./useMessageText"
import {usePromptHistory} from "./usePromptHistory"
import {useSlash} from "./useSlash"
import WaitingQueue from "./WaitingQueue.vue"

const HINT = "Ask or describe a task. Enter sends, Shift+Enter adds a line, / opens commands, drop files to attach."
const PHONE_HINT = "Ask or describe a task"
const {store, activeId, session, busy, waiting, ready} = useActiveSession()
const editor = ref<InstanceType<typeof PromptEditor>>()
const form = ref<HTMLFormElement>()
const addButton = ref<HTMLButtonElement>()
const tableButton = ref<HTMLButtonElement>()
const tableMenu = ref<InstanceType<typeof TableMenu>>()
const editingTable = ref(false) // as the menu opened, so it does not change while it closes
const addMenu = ref<InstanceType<typeof MenuPopover>>()
const fileInput = ref<HTMLInputElement>()
const caret = ref<number | null>(null)
let accepting = false

const history = usePromptHistory(computed(() => session.value?.messages))
const slash = useSlash(() => session.value?.meta.cwd ?? "")
const {menu: slashMenu, visible: slashCommands, opened: slashOpened, active: slashActive} = slash
const input = () => editor.value?.input()
const {attachments, files, dropping, setFiles, removeFile, onFiles, onPaste, onDragOver, onDrop} =
  useAttachments(activeId, () => input()?.focus())
const {text, markdown, setText, read, fill: fillDraft, take} = useMessageText(store, activeId, {attachments, setFiles})
const suggestion = computed(() => session.value ? slash.suggest(text.value, caret.value) : null)

const locked = computed(() => !session.value)
const empty = computed(() => !markdown().trim())
// While a turn runs the button stops it, until something is typed to send.
const stops = computed(() => busy.value && empty.value)
const spinner = computed(() => Boolean(session.value?.starting)
  || actionPending(activeId.value, "send") || actionPending(activeId.value, "stop"))
const sendDisabled = computed(() => locked.value || (!spinner.value && !busy.value && empty.value))
// The spinner only blocks the button while it acts as the stop button (nothing typed).
const sendBlocked = computed(() => sendDisabled.value || (spinner.value && empty.value))
// Present without a value: "true" would also dim the button.
const busyAttr = computed(() => (spinner.value ? {"aria-busy": ""} : {}) as Record<string, string>)
const sendName = computed(() => stops.value ? "Stop response" : "Send message")
const placeholder = computed(() => waiting.value ? "Answer the permission request, or type to add to the turn"
  : busy.value ? "Enter to send now, Ctrl+Enter to queue" : narrow.value ? PHONE_HINT : HINT)

// A suggestion shows only while the caret sits in the box, or the focus is in the slash menu.
function refreshCaret() {
  const box = input()
  const focus = document.activeElement
  if (box && focus === box) {
    caret.value = box.selectionStart === box.selectionEnd ? box.selectionStart : null
    saveSelection(activeId.value, box.selectionStart, box.selectionEnd)
  } else caret.value = focus?.closest("#slash-menu") ? text.value.length : null
}
async function toEnd(value: string) {
  setText(value)
  await nextTick()
  await editor.value?.toEnd()
  refreshCaret()
}
function focus() {
  if (!input()?.disabled && !document.querySelector("dialog:modal")) input()?.focus({preventScroll: true})
}
async function sendText(value: string, queue = false) {
  const copy = value.trim()
  const id = activeId.value
  const target = session.value
  if (!copy || id === null || !target) return
  const joining = actionPending(id, "send")
  slash.close()
  const {files: sentFiles, settle} = take(id, value)
  history.reset()
  const success = await runAction(store, joining ? "add" : "send", async () => {
    await rewindDone(id)
    // Not ready for a new turn, or another chat was opened while the rewind ran: the server takes it from here.
    if (joining || activeId.value !== id || !ready.value || target.starting) return store.actions.add(copy, sentFiles, queue, id)
    if (await store.actions.send(copy, sentFiles) === false) throw new Error("The message could not be sent yet. Try again.")
  })
  settle(success)
}

function submit() {
  if (sendBlocked.value) return
  if (!stops.value) return void sendText(markdown())
  const held = (session.value?.waiting ?? []).map((item) => item.text)
  if (held.length) setText(held.join("\n"))
  void runAction(store, "stop", () => store.actions.stop())
}

function filterSlash() {
  if (accepting) return
  const value = markdown().trimStart()
  if (/^\/\S*$/.test(value)) void slash.show(value, input(), false)
  else slash.close()
}
function onEdit(composing: boolean) {
  history.reset()
  if (!composing) filterSlash()
}
function accept(): boolean {
  const found = suggestion.value
  const box = input()
  if (!found || !box) return false
  accepting = true
  box.focus()
  box.setRangeText(found.text, found.start, found.end, "end")
  editor.value!.changed()
  accepting = false
  slash.close()
  return true
}
const plain = (event: KeyboardEvent) => !event.shiftKey && !event.ctrlKey && !event.metaKey && !event.altKey
const accepts = (event: KeyboardEvent) => ["Tab", "ArrowRight", "Enter"].includes(event.key) && plain(event)

function onSlashKey(event: KeyboardEvent) {
  if (accepts(event) && accept()) event.preventDefault()
  else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
    event.preventDefault()
    slash.move(event.key === "ArrowDown" ? 1 : -1)
  }
}
function onKeydown(event: KeyboardEvent) {
  if (event.defaultPrevented || event.isComposing || event.keyCode === 229) return
  const cell = (event.target as HTMLElement).matches("[data-cell]") && event.key === "Enter"
  if (event.target !== input() && !cell) return
  if (suggestion.value && accepts(event)) {
    event.preventDefault()
    accept()
    return
  }
  if (event.key === "ArrowUp" || event.key === "ArrowDown") {
    if (slashOpened.value) {
      event.preventDefault()
      slash.move(event.key === "ArrowDown" ? 1 : -1)
      return
    }
    const step = history.walk(event.key, markdown())
    if (!step) return
    event.preventDefault()
    if (step.text !== null) void toEnd(step.text)
  } else if (event.key === "Enter" && !event.shiftKey) {
    event.preventDefault()
    if (busy.value) void sendText(markdown(), event.ctrlKey || event.metaKey)
    else if (!sendDisabled.value) form.value?.requestSubmit()
  }
}

function onSlashToggle(open: boolean) {
  slashOpened.value = open
  if (!open) slashActive.value = undefined
}
function pickCommand(command: string) {
  void sendText(command)
  focus()
}
function showSlash() {
  addMenu.value?.close()
  if (!locked.value) void slash.show("/", input(), true)
}
function attach() {
  addMenu.value?.close()
  fileInput.value?.click()
}
function list(numbered: boolean) {
  addMenu.value?.close()
  input()?.focus()
  editor.value?.list(numbered)
}
function openTable() {
  editingTable.value = editor.value?.inTable ?? false
  addMenu.value?.close()
  tableMenu.value?.open()
}
const dialogs = useDialogs()
function openReport(kind: string) {
  addMenu.value?.close()
  dialogs.open("info", kind)
}
// The insert runs once the modal has closed; while it is open the page behind cannot take the focus.
const pendingInsert = ref<{text: string; selection: {start: number; end: number} | null} | null>(null)
function insertPromptText(value: string, saved: {start: number; end: number} | null) {
  pendingInsert.value = {text: value, selection: saved}
}
async function flushInsert() {
  const job = pendingInsert.value
  pendingInsert.value = null
  if (!job) return
  await insertPrompt(editor.value, job.text, job.selection)
  refreshCaret()
}
function openPromptLibrary() {
  if (locked.value) return
  addMenu.value?.close()
  const box = input()
  if (box) saveSelection(activeId.value, box.selectionStart, box.selectionEnd)
  dialogs.open("prompt-library")
}
function onAddKey(event: KeyboardEvent) {
  if (event.key !== "ArrowDown") return
  event.preventDefault()
  addMenu.value?.open(addButton.value)
  addMenu.value?.focusFirst()
}
function takeQueued(id: string, value: string) {
  const draft = read(id)
  fill(id, {...draft, text: [value, draft.text].filter(Boolean).join("\n")})
  if (id === activeId.value) input()?.focus()
}
// The thread's "Retry from here" reads the box, fills it, and may put the old content back.
function fill(id: string, draft: Draft) {
  fillDraft(id, draft)
  if (id === activeId.value) history.reset()
}

watch(activeId, () => {
  pendingInsert.value = null
  dialogs.close("prompt-library")
  history.reset()
  slash.close()
  clearSelection()
})
watch(locked, (value) => { if (value) slash.close() })
watch(text, () => nextTick(refreshCaret))

onMounted(() => window.addEventListener("bridge:prompts", openPromptLibrary))
onUnmounted(() => window.removeEventListener("bridge:prompts", openPromptLibrary))

defineExpose({read, fill, focus, showSlash})
</script>

<template>
  <WaitingQueue @edit="takeQueued" />
  <PromptLibraryDialog @insert="insertPromptText" @closed="flushInsert" />
  <form id="composer" ref="form" class="composer" aria-label="Message composer" :aria-disabled="locked"
    :data-drop="dropping ? '' : undefined" @submit.prevent="submit" @keydown="onKeydown" @paste="onPaste"
    @dragover="onDragOver" @dragleave="dropping = false" @drop="onDrop">
    <label for="prompt"><span class="sr-only">Message</span> <span id="prompt-history-count" class="prompt-history-count"
      :hidden="!history.indicator.value" :title="history.indicator.value?.title"
      :aria-label="history.indicator.value?.label">{{ history.indicator.value?.text }}</span></label>
    <AttachmentTiles :files="files" @remove="removeFile" />
    <PromptEditor ref="editor" v-model="text" input-id="prompt" :disabled="locked" :placeholder="suggestion?.suffix ? '' : placeholder" :suffix="suggestion?.suffix"
      @edit="onEdit" @caret="refreshCaret" />
    <input id="file-input" ref="fileInput" type="file" multiple hidden @change="onFiles">
    <div class="row composer-actions">
      <div class="row composer-tools">
        <button id="add-button" ref="addButton" type="button" class="icon-button" aria-label="Add to message" title="Add to message"
          popovertarget="add-menu" :disabled="locked" @keydown="onAddKey"><Icon name="plus" /></button>
        <button v-if="!narrow" type="button" class="icon-button" aria-label="Bulleted list" title="Bulleted list" :disabled="locked"
          @mousedown.prevent @click="editor?.list(false)"><Icon name="list" /></button>
        <button v-if="!narrow" type="button" class="icon-button" aria-label="Numbered list" title="Numbered list" :disabled="locked"
          @mousedown.prevent @click="editor?.list(true)"><Icon name="list-numbers" /></button>
        <button v-if="!narrow" id="table-button" ref="tableButton" type="button" class="icon-button" aria-label="Table" title="Table" :disabled="locked"
          popovertarget="table-menu" @click="editingTable = editor?.inTable ?? false"><Icon name="table" /></button>
      </div>
      <button v-if="!narrow" id="mic" type="button" class="icon-button" aria-label="Microphone" title="Microphone" :disabled="locked"><Icon name="mic" /></button>
      <button id="send" class="icon-button primary" type="submit" :aria-label="sendName" :title="sendName" :disabled="sendDisabled"
        :aria-disabled="sendBlocked" v-bind="busyAttr" :data-stops="stops && !spinner ? '' : undefined">
        <svg class="icon" aria-hidden="true" :hidden="spinner ? '' : undefined"><use :href="stops ? '#i-stop' : '#i-send'" /></svg>
        <span id="send-spinner" class="spinner" aria-hidden="true" :hidden="!(spinner || stops)" />
      </button>
    </div>
  </form>
  <MenuPopover id="add-menu" ref="addMenu" :anchor="addButton" aria-label="Add to message">
    <button id="insert-prompt" type="button" :disabled="locked" @click="openPromptLibrary">Insert prompt</button>
    <button id="attach-example" type="button" @click="attach">Attach files</button>
    <template v-if="narrow">
      <button type="button" @click="list(false)">Bulleted list</button>
      <button type="button" @click="list(true)">Numbered list</button>
      <button type="button" @click="openTable">{{ editor?.inTable ? "Edit table" : "Table" }}</button>
    </template>
    <button id="show-slash" type="button" @click="showSlash">Slash commands</button>
    <button v-for="[kind, label] in reports" :key="kind" type="button" class="add-report" @click="openReport(kind)">{{ label }}</button>
  </MenuPopover>
  <TableMenu ref="tableMenu" :anchor="tableButton" :editing="editingTable" @insert="(columns, rows) => editor?.insertTable(emptyTable(columns, rows))"
    @act="editor?.act($event)" />
  <SlashMenu ref="slashMenu" :anchor="form" :commands="slashCommands" :active="slashActive" @pick="pickCommand"
    @activate="slashActive = $event; refreshCaret()" @key="onSlashKey" @toggle="onSlashToggle" />
</template>
