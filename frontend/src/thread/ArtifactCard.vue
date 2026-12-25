<script setup lang="ts">
import {computed, onMounted, onUnmounted, ref} from "vue"
import {artifactHeight, artifactPage} from "../lib/artifact-page"
import CopyButton from "../ui/CopyButton.vue"
import Icon from "../ui/Icon.vue"

// Shows `code`, or the HTML file at `href`.
const props = defineProps<{title: string; code?: string; href?: string}>()

const frame = ref<HTMLIFrameElement>()
const loaded = ref<string>()
const failed = ref(false)
const source = ref(false)
const height = ref(320)
const code = computed(() => props.code ?? loaded.value)
const name = computed(() => props.title || "Artifact")

function onMessage(event: MessageEvent) {
  if (event.source && event.source === frame.value?.contentWindow) height.value = artifactHeight(event.data) ?? height.value
}
async function load(href: string) {
  try {
    const response = await fetch(href)
    if (!response.ok) throw new Error(String(response.status))
    loaded.value = await response.text()
  } catch { failed.value = true }
}
onMounted(() => {
  window.addEventListener("message", onMessage)
  if (props.href) void load(props.href)
})
onUnmounted(() => window.removeEventListener("message", onMessage))
</script>

<template>
  <figure class="artifact-card">
    <figcaption class="row spread">
      <span class="artifact-name">{{ name }}</span>
      <span class="row">
        <button type="button" class="icon-button" :aria-pressed="source" aria-label="Show code" title="Show code"
          :disabled="code === undefined" @click="source = !source"><Icon name="code" /></button>
        <CopyButton :get-text="() => code ?? ''" label="Copy code" />
        <button type="button" class="icon-button" aria-label="Full screen" title="Full screen (Esc closes it)"
          :disabled="code === undefined || source" @click="frame?.requestFullscreen()"><Icon name="expand" /></button>
      </span>
    </figcaption>
    <p v-if="failed" class="artifact-note small muted">Could not show this page. The file is not in the project folder.</p>
    <p v-else-if="code === undefined" class="artifact-note small muted row"><span class="spinner" aria-hidden="true" />Loading</p>
    <template v-else>
      <pre v-if="source" tabindex="0" :aria-label="name + ' code'">{{ code }}</pre>
      <iframe v-show="!source" ref="frame" sandbox="allow-scripts" :srcdoc="artifactPage(code)" :title="name" :style="{height: height + 'px'}" />
    </template>
  </figure>
</template>
