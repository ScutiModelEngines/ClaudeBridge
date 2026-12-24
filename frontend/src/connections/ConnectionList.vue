<script setup lang="ts">
import {computed, ref, watch} from "vue"
import type {Connection} from "../api/types"
import {providerGroup, providerRank} from "../lib/labels"
import Icon from "../ui/Icon.vue"

const props = defineProps<{providers: Connection[]; current: string}>()
const emit = defineEmits<{select: [id: string]}>()
const nav = ref<HTMLElement>()
const indicator = ref<HTMLElement>()
let target: HTMLElement | null = null

const rows = computed(() => [...props.providers].sort((a, b) => providerRank(a.id) - providerRank(b.id)))
// A gap between the groups, the same as in the model picker.
const gapBefore = (index: number) => index > 0 && providerGroup(rows.value[index].id) !== providerGroup(rows.value[index - 1].id)
const hasIcon = (id: string) => Boolean(document.getElementById("i-p-" + id))

// The same sliding highlight as the side panel: it follows the pointer and rests on the open section.
function move(button: HTMLElement | null | undefined) {
  const node = indicator.value
  if (!node) return
  target = button ?? null
  if (!button) { node.classList.remove("visible"); return }
  const showing = node.classList.contains("visible")
  if (!showing) node.style.transition = "none"
  node.style.transform = `translateY(${button.offsetTop}px)`
  node.style.height = `${button.offsetHeight}px`
  if (!showing) {
    node.getBoundingClientRect()
    node.style.transition = ""
  }
  node.classList.add("visible")
}
// On phones the list is a strip that scrolls sideways.
function center() {
  const open = nav.value?.querySelector<HTMLElement>("[aria-current]")
  if (open) nav.value?.scrollTo?.({left: open.offsetLeft - (nav.value.clientWidth - open.offsetWidth) / 2, behavior: "smooth"})
}
const rest = () => move(nav.value?.querySelector<HTMLElement>("[aria-current]"))

function onPointerOver(event: PointerEvent) {
  const button = (event.target as Element).closest("button")
  if (event.pointerType !== "touch" && button && button !== target) move(button) // a gap keeps the last highlight
}

watch(() => [props.current, rows.value], () => { center(); if (!nav.value?.matches(":hover")) rest() }, {flush: "post"})
defineExpose({rest})
</script>

<template>
  <nav ref="nav" class="connections-list" aria-label="Connection sections" @pointerover="onPointerOver" @pointerleave="rest">
    <span ref="indicator" class="connections-indicator" aria-hidden="true" />
    <template v-for="(provider, index) in rows" :key="provider.id">
      <span v-if="gapBefore(index)" class="connections-gap" />
      <button type="button" class="connections-item" :data-id="provider.id" :data-ready="provider.ready ? '' : undefined"
        :aria-current="provider.id === current ? 'page' : undefined" :title="provider.name" @click="emit('select', provider.id)">
        <span class="connections-icon"><Icon v-if="hasIcon(provider.id)" :name="`p-${provider.id}`" /></span>
        <span class="connections-name">{{ provider.name }}</span>
      </button>
    </template>
  </nav>
</template>
