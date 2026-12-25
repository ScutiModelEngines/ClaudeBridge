<script setup lang="ts">
import {computed, nextTick, ref, useId} from "vue"
import Icon from "../ui/Icon.vue"
import MenuPopover from "../ui/MenuPopover.vue"
import {narrow} from "../ui/narrow"
import {filterModels} from "./filterModels"
import type {ModelOption} from "./useTiers"

// A dropdown of models with a search field; an id that is not listed can be typed there.
const props = defineProps<{label: string; options: ModelOption[]; describedby?: string}>()
const value = defineModel<string>({required: true})
const trigger = ref<HTMLButtonElement>()
const menu = ref<InstanceType<typeof MenuPopover>>()
const search = ref<HTMLInputElement>()
const list = ref<HTMLElement>()
const expanded = ref(false)
const height = ref("") // kept while the list gets shorter, so the menu does not jump
const query = ref("")
const id = useId()
const chosen = computed(() => props.options.find((option) => option.value === value.value)?.label ?? value.value)
const found = computed(() => filterModels(props.options, query.value))

async function onToggle(open: boolean) {
  expanded.value = open
  query.value = height.value = ""
  if (!open) return
  if (!narrow.value) search.value?.focus()
  await nextTick()
  height.value = `${Math.min(list.value?.offsetHeight ?? 0, 200)}px`
}

function select(model: string) {
  value.value = model
  menu.value?.close()
  trigger.value?.focus()
}

function selectFirst() {
  const first = found.value.shown[0]?.value ?? found.value.typed
  if (query.value.trim() && first) select(first)
}
</script>

<template>
  <button ref="trigger" class="dropdown-button" type="button" :aria-label="`${label}: ${chosen}`" :aria-describedby="describedby"
    :aria-expanded="expanded" :popovertarget="id" @keydown.down.prevent="menu?.open(trigger)">
    <span>{{ chosen }}</span> <Icon name="down" />
  </button>
  <MenuPopover :id="id" ref="menu" class="model-menu" :anchor="trigger" fit :aria-label="`${label} options`" @toggle="onToggle">
    <input ref="search" v-model="query" type="search" class="model-search" placeholder="Search or type a model ID"
      :aria-label="`Search or type a model ID for ${label}`" autocomplete="off" spellcheck="false"
      @keydown.enter.prevent="selectFirst" @keydown.home.stop @keydown.end.stop>
    <div v-if="expanded" ref="list" :style="{minHeight: height}">
      <template v-for="(option, index) in found.shown" :key="option.value">
        <hr v-if="index > 0 && option.group !== found.shown[index - 1].group">
        <button type="button" :aria-pressed="option.value === value" @click="select(option.value)">{{ option.label }}</button>
      </template>
      <button v-if="found.typed" type="button" @click="select(found.typed)">Use “{{ found.typed }}”</button>
      <p v-if="found.more" class="model-more small muted">{{ found.more }} more. Type to narrow the list.</p>
    </div>
  </MenuPopover>
</template>
