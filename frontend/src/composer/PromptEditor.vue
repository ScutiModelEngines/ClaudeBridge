<script setup lang="ts">
import {computed, nextTick, ref, shallowRef, watch} from "vue"
import {isProse} from "../lib/prompt-edit"
import {bodyStart} from "../lib/prompt-lists"
import {copiedCells, emptyTable, toParts, toText, type PromptPart, type Table} from "../lib/prompt-table"
import type {PromptField} from "./prompt-field"
import PromptTable from "./PromptTable.vue"
import PromptText from "./PromptText.vue"
import type {TableAction} from "./tableActions"
import {formatList} from "./textFormatting"

type Part = PromptPart & {key: number}

const props = defineProps<{disabled: boolean; placeholder?: string; suffix?: string; inputId?: string; label?: string}>()
// Markdown with compact fences (prompt-fences). Tables are shown as cells, the rest as text.
const text = defineModel<string>({required: true})
const emit = defineEmits<{edit: [composing: boolean]; caret: []}>()

let keys = 0
const parts = shallowRef<Part[]>([])
const active = ref<number>() // key of the part that had the focus last
const texts = new Map<number, InstanceType<typeof PromptText>>()
const tables = new Map<number, InstanceType<typeof PromptTable>>()
const hasTables = computed(() => parts.value.length > 1)
const inTable = computed(() => parts.value.some(({key, kind}) => key === active.value && kind === "table"))

// Changes to the shape of the tables. A cell undoes its own text, and text above and below does too.
let reshaped: {before: string; after: string}[] = []
const shape = (list: PromptPart[]) => list.map((part) => part.kind === "table" ? [part.rows.length, part.rules.length] : "").join(";")

// The same key for the same place, so a text box that stays keeps its focus.
function read(value: string) {
  parts.value = toParts(value).map((part, index) =>
    ({...part, key: parts.value[index]?.kind === part.kind ? parts.value[index].key : ++keys}))
}
watch(text, (value) => {
  if (value === toText(parts.value)) return
  reshaped = []
  read(value)
}, {flush: "sync"})
read(text.value)

function write(next: Part[], composing = false) {
  if (shape(next) !== shape(parts.value)) reshaped.push({before: toText(parts.value), after: toText(next)})
  parts.value = next
  text.value = toText(next)
  emit("edit", composing)
}
const indexOf = (key: number) => parts.value.findIndex((part) => part.key === key)
const replace = (key: number, part: PromptPart) => parts.value.map((old) => old.key === key ? {...part, key} : old)

function keep<T>(map: Map<number, T>, key: number, item: unknown) {
  if (item) map.set(key, item as T)
  else map.delete(key)
}
// The text box that slash commands, lists and new tables use.
function currentText(): Part & {kind: "text"} {
  const all = parts.value.filter((part) => part.kind === "text")
  return all.find(({key}) => key === active.value) ?? all[all.length - 1]
}
const input = () => texts.get(currentText().key)?.el
async function focusText(key: number, caret: number) {
  await nextTick()
  const box = texts.get(key)?.el
  box?.focus()
  box?.setSelectionRange(caret, caret)
}

async function insertTable(table: Table) {
  const target = currentText()
  const box = input()
  if (!box || !isProse(target.text, box.selectionStart)) return
  const before = target.text.slice(0, box.selectionStart).replace(/\n+$/, "")
  const after = target.text.slice(box.selectionEnd).replace(/^\n+/, "")
  const key = ++keys
  write(parts.value.flatMap((part): Part[] => part.key !== target.key ? [part]
    : [{...target, text: before}, {kind: "table", ...table, key}, {kind: "text", text: after, key: ++keys}]))
  await nextTick()
  tables.get(key)?.focusCell(0, 0)
}
function removeTable(key: number) {
  const index = indexOf(key)
  const [before, after] = [parts.value[index - 1], parts.value[index + 1]] as (Part & {kind: "text"})[]
  const joined = [before.text, after.text].filter(Boolean).join("\n")
  write([...parts.value.slice(0, index - 1), {...before, text: joined}, ...parts.value.slice(index + 2)])
  void focusText(before.key, before.text.length)
}
function leaveTable(key: number, step: 1 | -1) {
  const next = parts.value[indexOf(key) + step]
  if (next.kind === "text") void focusText(next.key, step === 1 ? 0 : next.text.length)
}

function onPaste(event: ClipboardEvent, key: number) {
  const cells = copiedCells(event.clipboardData)
  if (cells) {
    event.preventDefault()
    void insertTable({...emptyTable(cells[0].length, 0), rows: cells})
  } else if (/^\|.*\|[ \t]*\r?\n\|/m.test(event.clipboardData?.getData("text/plain") ?? "")) {
    // A pasted Markdown table turns into cells once the browser has put it in.
    setTimeout(() => {
      const next = toParts(toText(parts.value))
      if (next.length === parts.value.length) return
      read(toText(parts.value))
      void focusText(parts.value[parts.value.length - 1].key, 0)
    })
  }
  active.value = key
}
// The caret walks from the text into the table beside it.
function onTextKey(event: KeyboardEvent, index: number) {
  if (event.defaultPrevented || event.isComposing || event.shiftKey || event.ctrlKey || event.metaKey || event.altKey) return
  const box = event.target as PromptField
  if (box.selectionStart !== box.selectionEnd) return
  const back = ["ArrowUp", "ArrowLeft", "Backspace"].includes(event.key) && box.selectionStart <= bodyStart(box.value, 0)
  const on = ["ArrowDown", "ArrowRight"].includes(event.key) && box.selectionStart === box.value.length
  const table = back ? parts.value[index - 1] : on ? parts.value[index + 1] : undefined
  if (!table) return
  event.preventDefault()
  if (back) tables.get(table.key)?.focusLast()
  else tables.get(table.key)?.focusCell(0, 0)
}

async function undoShape(event: KeyboardEvent) {
  const last = reshaped[reshaped.length - 1]
  if (event.key.toLowerCase() !== "z" || !(event.ctrlKey || event.metaKey) || event.shiftKey || last?.after !== text.value) return
  event.preventDefault()
  event.stopPropagation()
  reshaped.pop()
  read(last.before)
  text.value = last.before
  emit("edit", false)
  await nextTick()
  const table = tables.get(active.value ?? -1)
  if (table) table.focusCell(0, 0)
  else input()?.focus()
}

async function toEnd() {
  const last = parts.value[parts.value.length - 1]
  if (last.kind === "text") await focusText(last.key, last.text.length)
}
defineExpose({
  input, inTable, toEnd, insertTable,
  changed: () => texts.get(currentText().key)?.changed(),
  list: (numbered: boolean) => { const box = input(); if (box) formatList(box, numbered) },
  act: (action: TableAction) => { if (active.value !== undefined) tables.get(active.value)?.act(action) },
})
</script>

<template>
  <div class="prompt-editor" :data-tables="hasTables ? '' : undefined" @keydown.capture="undoShape">
    <template v-for="(part, index) in parts" :key="part.key">
      <PromptTable v-if="part.kind === 'table'" :ref="(item) => keep(tables, part.key, item)" :table="part" :disabled="disabled"
        @change="write(replace(part.key, {kind: 'table', ...$event}))" @remove="removeTable(part.key)"
        @leave="leaveTable(part.key, $event)" @active="active = part.key" />
      <PromptText v-else :ref="(item) => keep(texts, part.key, item)" :model-value="part.text" :disabled="disabled"
        :input-id="index === parts.length - 1 ? inputId : undefined" :label="label ?? (index < parts.length - 1 ? 'Text above the table' : undefined)"
        :placeholder="hasTables ? '' : placeholder" :suffix="hasTables ? undefined : suffix"
        :data-slim="!part.text && index < parts.length - 1 ? '' : undefined"
        @update:model-value="write(replace(part.key, {kind: 'text', text: $event}), true)" @edit="emit('edit', $event)"
        @caret="emit('caret')" @focusin="active = part.key" @keydown="onTextKey($event, index)" @paste="onPaste($event, part.key)" />
    </template>
  </div>
</template>
