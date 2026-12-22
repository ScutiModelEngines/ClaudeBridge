<script setup lang="ts">
import {computed, nextTick, onUnmounted, ref} from "vue"
import Icon from "../ui/Icon.vue"
import {findMatches, revealMatch, textBlock} from "./chat-search"

const props = defineProps<{thread: HTMLElement | undefined; history: HTMLElement | undefined}>()
const emit = defineEmits<{toggle: [open: boolean, restoreFocus: boolean]}>()

const form = ref<HTMLFormElement>()
const input = ref<HTMLInputElement>()
const query = ref("")
const shown = ref(false)
const matches = ref<Range[]>([])
const index = ref(0)
let open = false
let fade = 0
let refreshTimer: ReturnType<typeof setTimeout> | undefined
let outlined: Element | undefined

const label = computed(() => matches.value.length ? (index.value + 1) + " of " + matches.value.length
  : query.value.trim() ? "No matches" : "")

function clearMark() {
  CSS.highlights?.delete("chat-match")
  outlined?.classList.remove("chat-match-current")
}

function showMatch(scroll: boolean) {
  clearMark()
  const range = matches.value[index.value]
  if (!range || !props.thread || !props.history) return
  const element = range.startContainer.parentElement!
  if (scroll) revealMatch(range, props.thread, props.history)
  if (CSS.highlights) CSS.highlights.set("chat-match", new Highlight(range))
  else {
    outlined = element.closest(textBlock) ?? element
    outlined.classList.add("chat-match-current")
  }
}

function refresh(reset: boolean) {
  clearTimeout(refreshTimer)
  refreshTimer = undefined
  const value = query.value.trim()
  matches.value = value && props.history ? findMatches(props.history, value) : []
  index.value = reset ? 0 : Math.min(index.value, Math.max(0, matches.value.length - 1))
  showMatch(reset)
}

function move(step: number) {
  if (refreshTimer) refresh(false)
  const count = matches.value.length
  if (!count) return
  index.value = (index.value + step + count) % count
  showMatch(true)
}

const observer = new MutationObserver(() => {
  if (query.value.trim() && !refreshTimer) refreshTimer = setTimeout(() => refresh(false), 160)
})

function close(restoreFocus = false) {
  observer.disconnect()
  query.value = ""
  refresh(true)
  if (!open) return
  open = false
  emit("toggle", false, restoreFocus)
  const element = form.value
  if (!element) return
  const token = ++fade
  element.getAnimations().forEach((animation) => animation.cancel())
  element.animate(
    [{opacity: 1, transform: "none"}, {opacity: 0, transform: "translateY(-8px)"}],
    {duration: 150, easing: "ease-in", fill: "forwards"}
  ).finished.then(() => { if (token === fade) shown.value = false }, () => {})
}

async function toggle() {
  if (open) { close(true); return }
  open = true
  fade++
  form.value?.getAnimations().forEach((animation) => animation.cancel())
  shown.value = true
  emit("toggle", true, false)
  await nextTick()
  form.value?.animate(
    [{opacity: 0, transform: "translateY(-8px)"}, {opacity: 1, transform: "none"}],
    {duration: 160, easing: "ease-out"}
  )
  if (props.history) observer.observe(props.history, {childList: true, characterData: true, subtree: true})
  input.value?.focus()
}

function typed(event: Event) {
  if ((event as InputEvent).isComposing) return
  refresh(true)
}

function keydown(event: KeyboardEvent) {
  if (event.isComposing) return
  if (event.key === "Escape") {
    event.preventDefault()
    close(true)
  } else if (event.key === "Enter" && event.shiftKey && event.target === input.value) {
    event.preventDefault()
    move(-1)
  }
}

onUnmounted(() => {
  observer.disconnect()
  clearTimeout(refreshTimer)
  clearMark()
})

defineExpose({toggle, close, hasMatch: () => matches.value.length > 0})
</script>

<template>
  <form ref="form" id="chat-search" class="chat-search row wrap" role="search" aria-label="Search this chat"
    :hidden="!shown" @submit.prevent="move(1)" @keydown="keydown">
    <input ref="input" v-model="query" type="search" id="chat-query" aria-label="Find in this chat" autocomplete="off"
      placeholder="Find in this chat" @input="typed" @compositionend="refresh(true)">
    <span class="small muted" id="chat-match-count" role="status">{{ label }}</span>
    <button type="button" class="icon-button" id="chat-match-previous" aria-label="Previous match" title="Previous match"
      :disabled="matches.length < 2" @click="move(-1)"><Icon name="down" /></button>
    <button type="button" class="icon-button" id="chat-match-next" aria-label="Next match" title="Next match"
      :disabled="matches.length < 2" @click="move(1)"><Icon name="down" /></button>
    <button type="button" class="icon-button" id="chat-search-close" aria-label="Close search" title="Close search"
      @click="close(true)"><Icon name="close" /></button>
  </form>
</template>
