<script setup lang="ts">
import {ref} from "vue"
import MenuPopover from "../ui/MenuPopover.vue"
import {tableActions, type TableAction} from "./tableActions"

// The size grid for a new table, or what can be done to the table with the caret.
defineProps<{anchor?: HTMLElement; editing: boolean}>()
const emit = defineEmits<{insert: [columns: number, rows: number]; act: [action: TableAction]}>()

const COLUMNS = 8
const ROWS = 6
const popover = ref<InstanceType<typeof MenuPopover>>()
const size = ref({columns: 0, rows: 0})
const at = (index: number) => ({columns: (index - 1) % COLUMNS + 1, rows: Math.ceil(index / COLUMNS)})
const label = ({columns, rows}: {columns: number; rows: number}) => `${columns} × ${rows} table`

function insert(index: number) {
  popover.value?.close()
  const {columns, rows} = at(index)
  emit("insert", columns, rows)
}
function act(action: TableAction) {
  popover.value?.close()
  emit("act", action)
}
function onKeydown(event: KeyboardEvent) {
  const by = {ArrowUp: -COLUMNS, ArrowDown: COLUMNS, ArrowLeft: -1, ArrowRight: 1}[event.key]
  if (!by) return
  event.preventDefault()
  const cells = [...(event.currentTarget as HTMLElement).querySelectorAll("button")]
  cells[cells.indexOf(event.target as HTMLButtonElement) + by]?.focus()
}
defineExpose({open: () => popover.value?.open()})
</script>

<template>
  <MenuPopover id="table-menu" ref="popover" :anchor="anchor" :aria-label="editing ? 'Table' : 'Insert table'"
    @toggle="size = {columns: 0, rows: 0}">
    <template v-if="editing">
      <button v-for="[action, name] in tableActions" :key="action" type="button" @click="act(action)">{{ name }}</button>
    </template>
    <template v-else>
      <div class="table-sizes" role="group" aria-label="Table size" @keydown="onKeydown">
        <button v-for="index in COLUMNS * ROWS" :key="index" type="button" :aria-label="label(at(index))" :tabindex="index === 1 ? 0 : -1"
          :data-in="at(index).columns <= size.columns && at(index).rows <= size.rows ? '' : undefined"
          @pointerenter="size = at(index)" @focus="size = at(index)" @click="insert(index)" />
      </div>
      <p class="table-size small muted" aria-hidden="true">{{ size.columns ? label(size) : "Insert table" }}</p>
    </template>
  </MenuPopover>
</template>
