<script setup lang="ts">
import {computed, onUnmounted, ref} from "vue"
import {isNewChatId} from "../shell/new-chats"
import MetricRing from "./MetricRing.vue"
import {useActiveSession} from "./useActiveSession"
import {useQuota} from "./useQuota"

const emit = defineEmits<{"show-context": []}>()
const {store, activeId, session} = useActiveSession()
const {reading} = useQuota(session, activeId)
const shortCount = (tokens: number) => tokens < 1000 ? `${tokens}` : `${(tokens / 1000).toFixed(tokens < 10_000 ? 1 : 0)}k`

const metrics = computed(() => {
  const context = session.value?.context
  const percent = context && context.window > 0 ? Math.round(context.percent ?? 100 * context.used / context.window) : null
  const list = [{key: "chat-context", label: "Ctx", button: !isNewChatId(activeId.value, store.state), percent, suffix: "", description: percent === null
    ? "Context: no reading yet"
    : `Context: ${percent}% · ${shortCount(context!.used)} / ${shortCount(context!.window)} tokens`}]
  for (const [key, label, minutes, name] of [["chat-limit-five", "5h", 300, "5 hour"], ["chat-limit-weekly", "7d", 10_080, "weekly"]] as const) {
    const limit = reading(minutes, name)
    if (limit) list.push({key, label, button: false, ...limit, percent: limit.percent})
  }
  return list
})

// One metric at a time takes the group; the pointer may wander over the others without switching.
const box = ref<HTMLElement>()
const rings = new Map<string, InstanceType<typeof MetricRing>>()
const focused = ref<{key: string; shift: number}>()
let frame = 0

function keep(key: string, ring: unknown) {
  if (ring) rings.set(key, ring as InstanceType<typeof MetricRing>)
  else rings.delete(key)
}
function focus(node: Element | null | undefined) {
  const key = node?.id
  const ring = key ? rings.get(key) : undefined
  const root = ring?.root
  if (!key || !root || !ring.details || !box.value) return void (focused.value = undefined)
  const first = rings.get("chat-context")!.root!
  const width = ring.details.scrollWidth + 4 + root.offsetWidth
  // Slide to the group's left edge, and further left when the text would not fit in the group.
  focused.value = {key, shift: -(root.offsetLeft - first.offsetLeft) - Math.max(0, width - box.value.clientWidth)}
}
const metricOf = (event: Event) => (event.target as Element).closest(".chat-metric")
function onOver(event: PointerEvent) {
  if (event.pointerType !== "touch" && !focused.value) focus(metricOf(event))
}
function onLeave() {
  focus(box.value?.querySelector(".chat-metric:focus-visible"))
}
function onFocusIn(event: FocusEvent) {
  if ((event.target as Element).matches(":focus-visible")) focus(metricOf(event))
}
function onFocusOut() {
  frame = requestAnimationFrame(() => {
    if (box.value && !box.value.matches(":hover") && !box.value.querySelector(".chat-metric:focus-visible")) focused.value = undefined
  })
}
onUnmounted(() => cancelAnimationFrame(frame))
</script>

<template>
  <div id="chat-metrics" ref="box" class="chat-metrics" role="group" aria-label="Context and plan usage"
    :data-focus="focused ? '' : undefined" @pointerover="onOver" @pointerleave="onLeave" @focusin="onFocusIn" @focusout="onFocusOut">
    <MetricRing v-for="metric in metrics" :id="metric.key" :key="metric.key" :ref="(ring) => keep(metric.key, ring)"
      :button="metric.button" :percent="metric.percent" :label="metric.label" :suffix="metric.suffix"
      :description="metric.description" :focused="focused?.key === metric.key" :shift="focused?.shift"
      @click="metric.button && emit('show-context')" />
  </div>
</template>
