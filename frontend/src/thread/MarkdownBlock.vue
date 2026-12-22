<script setup lang="ts">
import {computed, onMounted, ref, shallowRef, watch} from "vue"
import CopyButton from "../ui/CopyButton.vue"
import {markdownHtml} from "./markdown-html"

const props = defineProps<{text: string; sessionId: string | null; caret?: boolean}>()

const body = ref<HTMLElement>()
const slots = shallowRef<HTMLElement[]>([])
const generation = ref(0)
const html = computed(() => markdownHtml(props.text, props.sessionId, !!props.caret))

// Each new HTML replaces the slots, so the copy buttons are mounted again.
function collect() {
  generation.value++
  slots.value = [...body.value?.querySelectorAll<HTMLElement>(".copy-slot") ?? []]
}
onMounted(collect)
watch(html, collect, {flush: "post"})

const codeOf = (slot: HTMLElement) => () => slot.previousElementSibling?.textContent ?? ""
</script>

<template>
  <div ref="body" class="message-markdown" v-html="html"></div>
  <Teleport v-for="(slot, index) in slots" :key="generation + '-' + index" :to="slot">
    <CopyButton :get-text="codeOf(slot)" label="Copy code" />
  </Teleport>
</template>
