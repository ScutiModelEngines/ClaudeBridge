import {computed, reactive, ref} from "vue"
import type {Connection} from "../api/types"

/** The model new sessions of a provider start on, as typed and as saved. */
export function useDefaultModel(provider: Connection) {
  const value = ref("")
  const saved = ref("")
  const dirty = computed(() => value.value.trim() !== saved.value)
  function fill(row: Connection) { value.value = saved.value = row.model ?? "" }
  function revert() { value.value = saved.value }
  fill(provider)
  return reactive({value, dirty, fill, revert})
}

export type DefaultModel = ReturnType<typeof useDefaultModel>
