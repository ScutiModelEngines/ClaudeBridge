<script setup lang="ts">
import {ref, useId} from "vue"
import Icon from "./Icon.vue"

withDefaults(defineProps<{modelValue: string; label: string; hint?: string; name?: string; placeholder?: string; autocomplete?: string}>(),
  {autocomplete: "off"})
const emit = defineEmits<{"update:modelValue": [value: string]}>()
const shown = ref(false)
const id = useId()

// Covers the key again, for example after saving.
function hide() { shown.value = false }
defineExpose({hide})

function onInput(event: Event) {
  emit("update:modelValue", (event.target as HTMLInputElement).value)
}
</script>

<template>
  <div class="connections-field">
    <label class="connections-label" :for="id">{{ label }}</label>
    <div class="field-with-button">
      <input :id="id" :type="shown ? 'text' : 'password'" :name="name" :value="modelValue" :placeholder="placeholder"
        :autocomplete="autocomplete" spellcheck="false" :aria-describedby="hint ? `${id}-hint` : undefined" @input="onInput">
      <button type="button" class="icon-button" :title="`${shown ? 'Hide' : 'Show'} ${label}`"
        :aria-label="`${shown ? 'Hide' : 'Show'} ${label}`" @click="shown = !shown">
        <Icon :name="shown ? 'eye-off' : 'eye'" />
      </button>
    </div>
    <span v-if="hint" :id="`${id}-hint`" class="connections-hint small muted">{{ hint }}</span>
  </div>
</template>
