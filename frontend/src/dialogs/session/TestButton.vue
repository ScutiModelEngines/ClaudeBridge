<script setup lang="ts">
import {inject, ref, watch} from "vue"
import {TransportKey} from "../../store/types"
import type {Transport} from "../../api/types"
import {press} from "../../ui/usePress"
import Icon from "../../ui/Icon.vue"

// Without a model it tests whether the provider is reachable; with one, a one-word answer (costs a few tokens).
const props = defineProps<{kind: "provider" | "model"; provider: string; model?: string}>()
const api = inject(TransportKey) as Transport
const button = ref<HTMLButtonElement>()
let run = 0

watch(() => [props.provider, props.model], () => { run++ })

function test() {
  const {kind, provider, model} = props
  if (!button.value || !provider || (kind === "model" && !model)) return
  const current = ++run
  void press(button.value, async () => {
    const {ok, message} = await api.testRoute(provider, kind === "model" ? model : undefined)
    if (current !== run) throw new Error("The choice changed. Test again.")
    if (!ok) throw new Error(message)
    return message
  }, {lazy: true, tip: (message) => (message as string) || "Works"})
}
</script>

<template>
  <button ref="button" type="button" class="icon-button test-button" :data-test="kind" :aria-label="'Test ' + kind"
    :title="kind === 'model' ? 'Test model (uses a few tokens)' : 'Test provider'" @click="test">
    <Icon name="pulse" />
  </button>
</template>
