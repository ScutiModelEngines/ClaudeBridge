<script setup lang="ts">
import {ref, useId} from "vue"
import SecretField from "../ui/SecretField.vue"

// The same for every provider with a key; the panel puts its own buttons in the slot.
defineProps<{hasKey: boolean; urlHint?: string; keyHint: string}>()
const url = defineModel<string>("url", {required: true})
const windowSize = defineModel<string>("window", {required: true})
const key = defineModel<string>("apiKey", {required: true})
const urlInput = ref<HTMLInputElement>()
const secret = ref<InstanceType<typeof SecretField>>()
const id = useId()

/** Whether the URL is usable; a bad one gets the focus. */
function check(): boolean {
  if (urlInput.value?.checkValidity()) return true
  urlInput.value?.focus()
  return false
}
defineExpose({check, hideKey: () => secret.value?.hide()})
</script>

<template>
  <section class="connections-section">
    <h4>Connection</h4>
    <div class="connections-toolbar"><slot /></div>
    <div class="connections-fields">
      <div class="connections-field">
        <label class="connections-label" :for="`${id}-url`">URL</label>
        <input :id="`${id}-url`" ref="urlInput" v-model="url" type="url" name="url" placeholder="https://" required
          autocomplete="off" spellcheck="false" :aria-describedby="urlHint ? `${id}-url-hint` : undefined">
        <span v-if="urlHint" :id="`${id}-url-hint`" class="connections-hint small muted">{{ urlHint }}</span>
      </div>
      <div class="connections-field">
        <label class="connections-label" :for="`${id}-window`">Context window</label>
        <input :id="`${id}-window`" v-model="windowSize" type="text" name="window" inputmode="numeric" autocomplete="off"
          spellcheck="false" :aria-describedby="`${id}-window-hint`">
        <span :id="`${id}-window-hint`" class="connections-hint small muted">In tokens. Leave blank for the default.</span>
      </div>
      <SecretField ref="secret" v-model="key" class="wide" name="key" label="API key" :hint="keyHint"
        :placeholder="hasKey ? 'Saved — type to replace' : ''" />
    </div>
  </section>
</template>
