<script setup lang="ts">
import {computed, onMounted, ref, shallowRef, watch} from "vue"
import CopyButton from "../ui/CopyButton.vue"
import ArtifactCard from "./ArtifactCard.vue"
import {markdownHtml} from "./markdown-html"
import MediaCard from "./MediaCard.vue"

const props = defineProps<{text: string; sessionId: string | null; caret?: boolean}>()

const body = ref<HTMLElement>()
const slots = shallowRef<HTMLElement[]>([])
const shows = shallowRef<HTMLElement[]>([])
const generation = ref(0)
const html = computed(() => markdownHtml(props.text, props.sessionId, !!props.caret))

// Each new HTML replaces the slots, so what they hold is mounted again.
function collect() {
  generation.value++
  slots.value = [...body.value?.querySelectorAll<HTMLElement>(".copy-slot") ?? []]
  shows.value = [...body.value?.querySelectorAll<HTMLElement>(".show-slot") ?? []]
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
  <Teleport v-for="(slot, index) in shows" :key="generation + '-show-' + index" :to="slot">
    <ArtifactCard v-if="slot.dataset.code !== undefined || /\.html?$/i.test(slot.dataset.path ?? '')"
      :title="slot.dataset.title ?? ''" :code="slot.dataset.code" :href="slot.dataset.href" />
    <MediaCard v-else :file="slot.dataset.path ?? ''" :href="slot.dataset.href" :title="slot.dataset.title" />
  </Teleport>
</template>
