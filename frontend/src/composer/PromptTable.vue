<script setup lang="ts">
import {computed, nextTick, ref} from "vue"
import {addColumn, addRow, copiedCells, deleteColumn, deleteRow, fillCells, type Table} from "../lib/prompt-table"
import Icon from "../ui/Icon.vue"
import type {TableAction} from "./tableActions"

const props = defineProps<{table: Table; disabled: boolean}>()
const emit = defineEmits<{
  change: [table: Table]
  remove: []
  /** The caret leaves over the top (-1) or the bottom (1). */
  leave: [step: 1 | -1]
  active: []
}>()
const root = ref<HTMLElement>()
let at = {row: 0, column: 0} // the cell the table menu acts on
const focused = ref<{row: number; column: number}>()
const hovered = ref<{row: number; column: number}>()
const near = computed(() => hovered.value ?? focused.value) // its row and column show their delete button
const doomed = ref<{row?: number; column?: number}>({}) // what the delete button under the pointer would take

function focusCell(row: number, column: number, end = true) {
  const cell = root.value?.querySelector<HTMLTextAreaElement>(`[data-cell="${row}-${column}"]`)
  cell?.focus()
  const caret = end ? cell?.value.length ?? 0 : 0
  cell?.setSelectionRange(caret, caret)
}
async function change(table: Table, row: number, column: number) {
  emit("change", table)
  await nextTick()
  focusCell(Math.min(row, table.rows.length - 1), Math.min(column, table.rules.length - 1))
}
function onFocus(row: number, column: number) {
  at = focused.value = {row, column}
  emit("active")
}

function act(action: TableAction) {
  const {row, column} = at
  const {table} = props
  if (action === "row-above") void change(addRow(table, row), row, column)
  else if (action === "row-below") void change(addRow(table, row + 1), row + 1, column)
  else if (action === "column-left") void change(addColumn(table, column), row, column)
  else if (action === "column-right") void change(addColumn(table, column + 1), row, column + 1)
  else if (action === "delete-row" && table.rows.length > 1) void change(deleteRow(table, row), row, column)
  else if (action === "delete-column" && table.rules.length > 1) void change(deleteColumn(table, column), row, column)
  else emit("remove")
}

function cut(action: "delete-row" | "delete-column", row: number, column: number) {
  doomed.value = {}
  hovered.value = undefined
  at = {row, column}
  act(action)
}

function onInput(event: Event, row: number, column: number) {
  const value = (event.target as HTMLTextAreaElement).value.replace(/\n/g, " ") // a Markdown cell is one line
  emit("change", {...props.table, rows: props.table.rows.map((cells, r) => r === row ? cells.map((cell, c) => c === column ? value : cell) : cells)})
}
function onPaste(event: ClipboardEvent, row: number, column: number) {
  const cells = copiedCells(event.clipboardData)
  if (!cells) return
  event.preventDefault()
  void change(fillCells(props.table, row, column, cells), row + cells.length - 1, column + cells[0].length - 1)
}

function step(row: number, column: number, by: 1 | -1): boolean {
  const {rows, rules} = props.table
  const next = row * rules.length + column + by
  if (next < 0) return false
  if (next === rows.length * rules.length) void change(addRow(props.table, rows.length), rows.length, 0)
  else focusCell(Math.floor(next / rules.length), next % rules.length)
  return true
}
function vertical(row: number, column: number, by: 1 | -1) {
  if (row + by < 0 || row + by >= props.table.rows.length) emit("leave", by)
  else focusCell(row + by, column)
}

function onKeydown(event: KeyboardEvent, row: number, column: number) {
  if (event.isComposing || event.ctrlKey || event.metaKey || event.altKey) return
  const box = event.target as HTMLTextAreaElement
  const {rows, rules} = props.table
  const atStart = box.selectionEnd === 0
  const atEnd = box.selectionStart === box.value.length
  const oneLine = box.clientHeight < 2 * parseFloat(getComputedStyle(box).lineHeight)
  let done = true
  if (event.key === "Tab") done = step(row, column, event.shiftKey ? -1 : 1)
  else if (event.key === "Enter" && event.shiftKey) {
    // As in a list: a new line in an empty last row ends the table.
    if (row > 1 && row === rows.length - 1 && rows[row].every((cell) => !cell.trim())) {
      emit("change", deleteRow(props.table, row))
      emit("leave", 1)
    } else void change(addRow(props.table, row + 1), row + 1, 0)
  } else if (event.shiftKey) done = false
  else if (event.key === "ArrowUp" && (atStart || oneLine)) vertical(row, column, -1)
  else if (event.key === "ArrowDown" && (atEnd || oneLine)) vertical(row, column, 1)
  else if (event.key === "ArrowLeft" && atStart) step(row, column, -1)
  else if (event.key === "ArrowRight" && atEnd && row * rules.length + column + 1 < rows.length * rules.length) {
    focusCell(column + 1 < rules.length ? row : row + 1, (column + 1) % rules.length, false)
  } else if (event.key === "Backspace" && rows.flat().every((cell) => !cell)) emit("remove")
  else done = false
  if (done) event.preventDefault()
}

defineExpose({act, focusCell, focusLast: () => focusCell(props.table.rows.length - 1, 0)})
</script>

<template>
  <div ref="root" class="prompt-table" @pointerleave="hovered = undefined" @focusout="focused = undefined">
    <div class="prompt-table-scroll">
      <table :style="{minWidth: table.rules.length * 88 + 'px'}">
        <tr v-for="(cells, row) in table.rows" :key="row">
          <component :is="row ? 'td' : 'th'" v-for="(cell, column) in cells" :key="column"
            :data-doomed="doomed.row === row || doomed.column === column ? '' : undefined"
            @pointerenter="hovered = {row, column}" @mousedown.self.prevent="focusCell(row, column)">
            <textarea rows="1" :data-cell="row + '-' + column" :value="cell" :disabled="disabled"
              :aria-label="`${row ? 'Row ' + row : 'Heading'}, column ${column + 1}`"
              @input="onInput($event, row, column)" @focus="onFocus(row, column)" @paste="onPaste($event, row, column)"
              @keydown="onKeydown($event, row, column)" />
            <button v-if="!row" type="button" class="table-cut" data-axis="column" tabindex="-1" :data-near="near?.column === column ? '' : undefined"
              :aria-label="`Delete column ${column + 1}`" title="Delete column" :disabled="disabled" @mousedown.prevent
              @pointerenter="doomed = {column}" @pointerleave="doomed = {}" @click="cut('delete-column', 0, column)"><Icon name="close" /></button>
            <button v-if="!column" type="button" class="table-cut" data-axis="row" tabindex="-1" :data-near="near?.row === row ? '' : undefined"
              :aria-label="row ? `Delete row ${row}` : 'Delete heading row'" title="Delete row" :disabled="disabled" @mousedown.prevent
              @pointerenter="doomed = {row}" @pointerleave="doomed = {}" @click="cut('delete-row', row, 0)"><Icon name="close" /></button>
          </component>
        </tr>
      </table>
    </div>
    <button type="button" class="table-add" data-side="right" tabindex="-1" aria-label="Add column" title="Add column" :disabled="disabled"
      @mousedown.prevent @click="change(addColumn(table, table.rules.length), 0, table.rules.length)"><Icon name="plus" /></button>
    <button type="button" class="table-add" data-side="bottom" tabindex="-1" aria-label="Add row" title="Add row" :disabled="disabled"
      @mousedown.prevent @click="change(addRow(table, table.rows.length), table.rows.length, 0)"><Icon name="plus" /></button>
  </div>
</template>
