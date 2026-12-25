<script setup lang="ts">
import {onMounted, onUnmounted, onUpdated, ref, watch} from "vue"
import {emptyFenceOffset, fenceEnd, fenceStart, openingFenceOffset, orphanedFenceOffsets, toMarkdown} from "../lib/prompt-fences"
import {MirrorText} from "./mirror"
import {onFormatInput, onFormatKey, onFormatPaste} from "./textFormatting"

defineProps<{disabled: boolean; placeholder: string; suffix?: string}>()
// The editor's own text: fenced code is compact here; toMarkdown() gives what is sent.
const text = defineModel<string>({required: true})
const emit = defineEmits<{
  // Typed or pasted by the user (or by a range edit), after the fences are tidied.
  edit: [composing: boolean]
  caret: []
}>()
const el = ref<HTMLTextAreaElement>()
const mirror = ref<HTMLElement>()

function syncScroll() {
  if (mirror.value && el.value) mirror.value.scrollTop = el.value.scrollTop
}
watch(text, (value) => {
  if (el.value && el.value.value !== value) el.value.value = value
}, {flush: "sync"})
onUpdated(syncScroll)

function changed(composing = false) {
  text.value = el.value!.value
  emit("edit", composing)
  emit("caret")
}

function promptInsertionCaret(value: string, caret: number): number {
  if (value[caret] === fenceStart) return caret + 1
  if (value[caret - 1] === fenceEnd) return caret - 1
  return caret
}

function onBeforeInput(raw: Event) {
  const event = raw as InputEvent
  const box = el.value!
  const caret = box.selectionStart
  if (event.isComposing) return
  if (box.selectionEnd !== caret) return onFormatInput(event)
  if (event.inputType === "deleteContentBackward") {
    const start = emptyFenceOffset(box.value, caret)
    if (start !== -1 && event.cancelable) {
      event.preventDefault()
      box.setRangeText("", start, start + 2, "start")
      changed()
    } else if (box.value[caret - 1] === fenceEnd) box.setSelectionRange(caret - 1, caret - 1)
  } else if (event.inputType === "insertText" || event.inputType === "insertFromPaste") {
    const insertion = promptInsertionCaret(box.value, caret)
    if (insertion !== caret) box.setSelectionRange(insertion, insertion)
  }
  onFormatInput(event)
}

function onInput(raw: Event) {
  const event = raw as InputEvent
  const box = el.value!
  if (!event.isComposing) {
    for (const offset of orphanedFenceOffsets(box.value)) box.setRangeText("", offset, offset + 1, "preserve")
    const caret = box.selectionStart
    if (event.inputType === "insertText" && event.data?.includes("`") && box.selectionEnd === caret) {
      const start = openingFenceOffset(box.value, caret)
      if (start !== -1) {
        box.setRangeText(fenceStart + fenceEnd, start, caret, "start")
        box.setSelectionRange(start + 1, start + 1)
      }
    }
  }
  changed(event.isComposing)
}

function onCopy(event: ClipboardEvent) {
  const box = el.value!
  const {selectionStart, selectionEnd} = box
  const selection = box.value.slice(selectionStart, selectionEnd)
  if (!/[\u2063\u2064]/.test(selection) || !event.clipboardData) return
  event.clipboardData.setData("text/plain", toMarkdown(selection).replace(/[\u2063\u2064]/g, ""))
  event.preventDefault()
  if (event.type === "cut" && !box.disabled) {
    box.setRangeText("", selectionStart, selectionEnd, "start")
    changed()
  }
}

function onSelection() {
  if (document.activeElement === el.value) emit("caret")
}
let blurFrame = 0
function onBlur() {
  blurFrame = requestAnimationFrame(() => emit("caret"))
}
onMounted(() => {
  el.value!.value = text.value
  document.addEventListener("selectionchange", onSelection)
})
onUnmounted(() => {
  cancelAnimationFrame(blurFrame)
  document.removeEventListener("selectionchange", onSelection)
})

defineExpose({el, changed})
</script>

<template>
  <div class="prompt-wrap">
    <div ref="mirror" class="prompt-mirror" id="prompt-mirror" aria-hidden="true"><MirrorText :text="text" :suffix="suffix" /></div>
    <textarea id="prompt" ref="el" rows="1" aria-controls="slash-menu" :placeholder="placeholder" :disabled="disabled"
      @keydown="onFormatKey" @paste="onFormatPaste" @beforeinput="onBeforeInput" @input="onInput" @compositionend="emit('edit', false)" @copy="onCopy" @cut="onCopy"
      @scroll="syncScroll" @focus="emit('caret')" @blur="onBlur" />
  </div>
</template>
