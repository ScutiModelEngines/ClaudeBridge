<script setup lang="ts">
import {computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch} from "vue"
import {topDialog} from "./dialog-motion"
import Icon from "./Icon.vue"
import {closeToast, holdToasts, toastState, touchToast} from "./toasts"

const GAP = 8
const PEEK = 10 // how far an older toast shows above the one in front of it
const READ_MS = 500 // resting the pointer this long counts as dealt with; brushing past does not

const host = ref<HTMLElement>()
const heights = reactive(new Map<number, number>())
const hovered = ref(false)
const focused = ref(false)
const held = computed(() => hovered.value || focused.value)
// Behind the boot animation nobody can read a toast: its time starts when the app is on screen.
const root = document.documentElement
const booting = ref(root.classList.contains("booting"))
const boot = new MutationObserver(() => {
  booting.value = root.classList.contains("booting")
  if (!booting.value) boot.disconnect()
})
if (booting.value) boot.observe(root, {attributeFilter: ["class"]})
watch(() => held.value || booting.value, holdToasts, {immediate: true})

// The settled toasts lie in one pile, the newest in front and lowest; newer ones wait below it. Held: all in a list.
const layout = computed(() => {
  const {toasts} = toastState
  const pile = held.value ? 0 : toasts.filter(({stacked}) => stacked).length
  const front = pile ? heights.get(toasts[pile - 1].id) : undefined
  let y = 0
  const cards = toasts.map((toast, index) => {
    const depth = Math.max(0, pile - 1 - index)
    const height = index < pile ? front : heights.get(toast.id)
    const style = {
      translate: `0 ${y}px`,
      scale: `${1 - depth * 0.06} 1`,
      height: height === undefined ? "auto" : `${height}px`,
      zIndex: index + 1,
    }
    y += depth ? PEEK : (height ?? 0) + GAP
    return {toast, style, behind: depth > 0}
  })
  return {cards, height: Math.max(0, y - GAP)}
})

function measure() {
  for (const node of host.value?.querySelectorAll<HTMLElement>(".toast-body") ?? []) {
    heights.set(Number(node.dataset.id), node.offsetHeight + 2) // the border of the card
  }
}
// A popover opened last is on top: again after a dialog or the notification list has opened.
function raise() {
  const node = host.value
  if (!node?.showPopover) return
  if (node.matches(":popover-open")) node.hidePopover()
  node.showPopover()
  measure()
}
function checkFocus() {
  const node = document.activeElement
  focused.value = !!node && !!host.value?.contains(node) && node.matches(":focus-visible")
}

onMounted(() => {
  raise()
  window.addEventListener("resize", measure)
})
onBeforeUnmount(() => {
  boot.disconnect()
  window.removeEventListener("resize", measure)
  holdToasts(false)
})
watch([topDialog, () => toastState.reading], () => nextTick(raise), {flush: "post"})
watch(() => toastState.toasts.map(({id}) => id), (ids) => {
  for (const id of heights.keys()) if (!ids.includes(id)) heights.delete(id)
  if (!ids.length) hovered.value = focused.value = false
  measure()
}, {flush: "post"})

// Moves, not enters: a toast that opens under a resting pointer is not being used.
let over = 0
let since = 0
function move(id: number) {
  hovered.value = true
  if (over === id) return
  over = id
  since = Date.now()
}
function leave(id: number) {
  if (over === id && Date.now() - since >= READ_MS) touchToast(id)
  over = 0
}
function press(id: number) {
  hovered.value = true
  touchToast(id)
}
function dismiss(id: number) {
  touchToast(id)
  closeToast(id)
}
</script>

<template>
  <!-- Inside an open modal dialog the toasts must be its children, or they are inert. -->
  <Teleport :to="topDialog ?? 'body'">
    <div ref="host" class="toasts" popover="manual" :data-beside="toastState.reading ? '' : undefined"
      :style="{height: layout.height + 'px'}" @pointerleave="hovered = false"
      @focusin="checkFocus" @focusout="nextTick(checkFocus)">
      <TransitionGroup name="toast" @after-leave="checkFocus">
        <div v-for="{toast, style, behind} in layout.cards" :key="toast.id" class="toast" :data-kind="toast.kind"
          :data-behind="behind ? '' : undefined" :style="style" :role="toast.kind === 'error' ? 'alert' : 'status'"
          @pointermove="move(toast.id)" @pointerleave="leave(toast.id)" @pointerdown="press(toast.id)"
          @focusin="touchToast(toast.id)">
          <div class="toast-body" :data-id="toast.id">
            <Icon :name="toast.kind === 'error' ? 'alert' : 'info'" />
            <div class="toast-copy"><p>{{ toast.text }}</p><p v-if="toast.detail" class="small muted">{{ toast.detail }}</p></div>
            <button type="button" class="icon-button" aria-label="Dismiss" title="Dismiss" @click="dismiss(toast.id)"><Icon name="close" /></button>
          </div>
        </div>
      </TransitionGroup>
    </div>
  </Teleport>
</template>
