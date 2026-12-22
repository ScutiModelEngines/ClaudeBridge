<script setup lang="ts">
import {onBeforeUnmount, onMounted, ref, watch} from "vue"
import {useSidePanel} from "./panel-state"

const SECTIONS_KEY = "bridge-panel-sections"
const FILL = 48

const props = defineProps<{section: string; label: string; summaryId?: string; defaultOpen?: boolean}>()
const panel = useSidePanel()

function saved(): Record<string, boolean> {
  try { return JSON.parse(localStorage.getItem(SECTIONS_KEY) ?? "{}") ?? {} } catch { return {} }
}
function remember(open: boolean) {
  try { localStorage.setItem(SECTIONS_KEY, JSON.stringify({...saved(), [props.section]: open})) } catch { /* private mode */ }
}

const stored = saved()[props.section]
const open = ref(typeof stored === "boolean" ? stored : props.defaultOpen === true)
// What each glyph shows (bars when open, else a chevron) and which show the hover tilde.
const bars = ref(Array<boolean>(FILL + 3).fill(open.value))
const tildes = ref(Array<boolean>(FILL + 3).fill(false))
const details = ref<HTMLDetailsElement>()
const fill = ref<HTMLElement>()
const glyphs: HTMLElement[] = []
const setRef = (node: unknown, index: number) => { if (node instanceof HTMLElement) glyphs[index] = node }

let timers: ReturnType<typeof setTimeout>[] = []
let hoverTimers: ReturnType<typeof setTimeout>[] = []
let bodyAnimations: Animation[] = []
let busy = false
const later = (work: () => void, delay: number) => timers.push(setTimeout(work, delay))

const reveal = (index: number, delay = 0) => glyphs[index]?.animate(
  [{opacity: 0, transform: "translateX(-3px)"}, {opacity: 1, transform: "none"}],
  {duration: 140, delay, easing: "ease-out", fill: "backwards"})
const visibleFill = () => Math.max(1, Math.ceil(((fill.value?.clientWidth ?? 0) + 3) / 15))

function cancelBody() {
  for (const animation of bodyAnimations) animation.cancel()
  bodyAnimations = []
}
function bodyItems(): Element[] {
  const direct = [...(details.value?.children ?? [])].filter((node) => node.tagName !== "SUMMARY" && !(node as HTMLElement).hidden)
  if (direct.length === 1 && direct[0].classList.contains("session-actions")) {
    return [...direct[0].children].filter((node) => node.tagName === "BUTTON" && !(node as HTMLElement).hidden)
  }
  if (direct.length === 2 && direct[0].classList.contains("identity") && direct[1].classList.contains("env-links")) {
    return [...direct[0].children, ...direct[1].children]
  }
  return direct
}
function animateBody(opening: boolean) {
  cancelBody()
  const items = bodyItems().filter((item) => item.getClientRects().length)
  const ordered = opening ? items : [...items].reverse()
  const hidden = {opacity: 0, transform: "translateY(-8px)"}
  const still = {opacity: 1, transform: "none"}
  bodyAnimations = ordered.map((item, index) => item.animate(opening ? [hidden, still] : [still, hidden],
    {duration: 160, delay: index * 30, easing: opening ? "ease-out" : "ease-in", fill: opening ? "backwards" : "forwards"}))
  return items.length ? (items.length - 1) * 30 + 160 : 0
}

function stopHover() {
  for (const timer of hoverTimers) clearTimeout(timer)
  hoverTimers = []
  tildes.value.fill(false)
}
function startHover() {
  stopHover()
  const count = 3 + Math.min(FILL, visibleFill())
  const step = 45
  const revert = count * step + 120
  for (let index = 0; index < count; index++) {
    hoverTimers.push(setTimeout(() => { tildes.value[index] = true }, index * step),
      setTimeout(() => { tildes.value[index] = false }, revert + index * step))
  }
  hoverTimers.push(setTimeout(startHover, revert + count * step + 180))
}
function onEnter(event: PointerEvent) {
  if (event.pointerType !== "touch") startHover()
}

function stopClick() {
  for (const timer of timers) clearTimeout(timer)
  timers = []
  cancelBody()
  busy = false
}

function toggle() {
  if (busy) return
  busy = true
  const next = !open.value
  if (next) details.value!.open = true
  const bodyDone = animateBody(next)
  const set = (index: number) => { bars.value[index] = next; reveal(index) }
  for (let index = 0; index < 3; index++) later(() => set(index), index * 80)
  const shownFill = visibleFill()
  for (let index = 0; index < FILL; index++) {
    if (index < shownFill) later(() => set(index + 3), 240 + index * 14)
    else bars.value[index + 3] = next
  }
  later(() => {
    open.value = next
    details.value!.open = next
    cancelBody()
    busy = false
    remember(next)
  }, Math.max(240 + shownFill * 14 + 140, bodyDone))
}

// "Show the context section": open that one and fold the others.
watch(() => panel.reveal.value?.stamp, () => {
  stopClick()
  open.value = panel.reveal.value?.section === props.section
  bars.value.fill(open.value)
  remember(open.value)
})

onMounted(() => { for (let index = 0; index < 3; index++) reveal(index, index * 80) })
onBeforeUnmount(() => { stopHover(); stopClick() })
</script>

<template>
  <details ref="details" class="panel-accordion" :data-section="section" :open="open">
    <summary :id="summaryId" @click.prevent="toggle" @pointerenter="onEnter" @pointerleave="stopHover">
      <span class="accordion-lead" aria-hidden="true">
        <span v-for="n in 3" :key="n" :ref="(node) => setRef(node, n - 1)" class="accordion-glyph" :class="{tilde: tildes[n - 1]}"><svg class="icon accordion-state"><use :href="bars[n - 1] ? '#i-bars' : '#i-chevron'" /></svg><svg class="icon accordion-tilde"><use href="#i-tilde" /></svg></span>
      </span>
      <span class="accordion-label">{{ label }}</span>
      <span ref="fill" class="accordion-fill" aria-hidden="true">
        <span v-for="n in FILL" :key="n" :ref="(node) => setRef(node, n + 2)" class="accordion-glyph" :class="{tilde: tildes[n + 2]}"><svg class="icon accordion-state"><use :href="bars[n + 2] ? '#i-bars' : '#i-chevron'" /></svg><svg class="icon accordion-tilde"><use href="#i-tilde" /></svg></span>
      </span>
    </summary>
    <slot />
  </details>
</template>
