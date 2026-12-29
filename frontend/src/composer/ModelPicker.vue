<script setup lang="ts">
import {computed, inject, ref, watch} from "vue"
import {autoChoice, modelChoices, type Choice} from "../lib/choices"
import {modelPreferenceScope, retryModelPreferences} from "./model-preferences"
import {providerLabel} from "../lib/labels"
import {StoreKey} from "../store/types"
import Icon from "../ui/Icon.vue"
import MenuPopover from "../ui/MenuPopover.vue"
import {groupModels, isFavorite, modelId, modelPreferences, reloadModelPreferences} from "./model-preferences"

const props = defineProps<{
  provider: string
  model: string
  auto: boolean
  value: string
  label: string
  disabled: boolean
}>()
// `pick` selects a model (value is the model id); `star` toggles a favorite without selecting it.
const emit = defineEmits<{pick: [value: string]; star: [id: string]; opened: []}>()
const store = inject(StoreKey)!
const button = ref<HTMLButtonElement>()
const menu = ref<InstanceType<typeof MenuPopover>>()
const expanded = ref(false)

watch(() => props.disabled, (disabled) => { if (disabled) menu.value?.close() })

const row = computed(() => store.state.providers.find(({id}) => id === props.provider))
const choices = computed<Choice[]>(() => modelChoices(store.state.providers, props.provider, props.auto ? "" : props.model))
const groups = computed(() => groupModels(choices.value, props.provider, row.value?.unavailable_models ?? [], props.auto ? undefined : props.model))
const grouped = computed(() => groups.value.favorites.length > 0 || groups.value.recents.length > 0)
const autoAvailable = computed(() => autoChoice(store.state.providers, props.provider).length > 0)
defineExpose({refocus: () => { if (document.activeElement === document.body && !props.disabled) button.value?.focus() }})
const providerName = computed(() => providerLabel(props.provider, store.state.providers))

const iconName = (name: string) => document.getElementById("i-" + name) ? name : "plug"
const idOf = (value: string) => modelId(props.provider, value)
// Reading modelPreferences here keeps the stars reactive to a toggle.
const starred = (value: string) => { void modelPreferences.value; return isFavorite(idOf(value)) }
// In auto mode no model row is the current choice; Auto itself carries the pressed state.
const isCurrent = (value: string) => !props.auto && value === props.value

function star(value: string, event: Event) {
  event.stopPropagation()
  emit("star", idOf(value))
}
function onKey(event: KeyboardEvent) {
  if (event.key !== "ArrowDown") return
  event.preventDefault()
  menu.value?.open(button.value)
  menu.value?.focusFirst()
}
// Picking the value already in use changes nothing, so it is not a selection.
function pick(value: string) {
  menu.value?.close()
  button.value?.focus()
  if (value === props.value) return
  emit("pick", value)
}
function onToggle(open: boolean) {
  expanded.value = open
  if (!open) return
  if (!modelPreferences.value.saveFailed) reloadModelPreferences()
  emit("opened")
}
</script>

<template>
  <button id="model-button" ref="button" type="button" popovertarget="model-menu" :title="label" :disabled="disabled"
    :aria-label="label" @keydown="onKey">
    <span>{{ label }}</span>
    <Icon name="down" />
  </button>
  <Teleport to="body">
    <MenuPopover id="model-menu" ref="menu" class="model-picker" :anchor="button" aria-label="Model options" @toggle="onToggle">
      <template v-if="expanded">
        <button v-if="modelPreferences.saveFailed" type="button" @click="retryModelPreferences()">Unsaved preferences · Retry</button>
        <p class="small muted">{{ modelPreferenceScope === "device" ? "Saved on this device" : "Favorites and recents last for this session" }}</p>
        <button v-if="autoAvailable" type="button" class="model-row model-auto" :aria-pressed="auto" @click="pick('auto')">
          <Icon name="t-auto" /><span class="model-choice-label">Auto · picks a tier for each request</span>
        </button>
        <section v-if="groups.favorites.length" class="model-group" aria-label="Favorites">
          <h5 class="model-group-title">Favorites</h5>
          <div v-for="choice in groups.favorites" :key="choice.value" class="model-row">
            <button type="button" class="model-choice" :aria-pressed="isCurrent(choice.value)" :disabled="choice.disabled"
              @click="pick(choice.value)">
              <Icon :name="iconName(choice.mark ?? 'plug')" /><span class="model-choice-label">{{ choice.label }}</span>
            </button>
            <button type="button" class="model-star" :aria-label="`Unstar ${choice.label}`" aria-pressed="true" title="Unstar"
              @click="star(choice.value, $event)">★</button>
          </div>
        </section>
        <section v-if="groups.recents.length" class="model-group" aria-label="Recent">
          <h5 class="model-group-title">Recent</h5>
          <div v-for="choice in groups.recents" :key="choice.value" class="model-row">
            <button type="button" class="model-choice" :aria-pressed="isCurrent(choice.value)" :disabled="choice.disabled"
              @click="pick(choice.value)">
              <Icon :name="iconName(choice.mark ?? 'plug')" /><span class="model-choice-label">{{ choice.label }}</span>
            </button>
            <button type="button" class="model-star" :aria-label="`Star ${choice.label}`" :aria-pressed="starred(choice.value)" title="Star"
              @click="star(choice.value, $event)">☆</button>
          </div>
        </section>
        <section v-if="groups.remaining.length" class="model-group" aria-label="All models">
          <h5 v-if="grouped" class="model-group-title">All models</h5>
          <div v-for="choice in groups.remaining" :key="choice.value" class="model-row">
            <button type="button" class="model-choice" :aria-pressed="isCurrent(choice.value)" :disabled="choice.disabled"
              @click="pick(choice.value)">
              <Icon :name="iconName(choice.mark ?? 'plug')" /><span class="model-choice-label">{{ choice.label }}</span>
            </button>
            <button type="button" class="model-star" :aria-label="`Star ${choice.label}`" :aria-pressed="starred(choice.value)" title="Star"
              @click="star(choice.value, $event)">☆</button>
          </div>
        </section>
        <p v-if="!choices.length" class="small muted model-empty">No models for {{ providerName }}.</p>
      </template>
    </MenuPopover>
  </Teleport>
</template>

<style scoped>
.model-group { display: grid; }
.model-group-title { margin: 6px 10px 2px; color: var(--muted); font-size: 11px; font-weight: 650; letter-spacing: .06em; text-transform: uppercase; }
.model-row { display: flex; align-items: center; gap: 2px; }
.model-auto { width: 100%; }
.model-choice { display: flex; flex: 1; align-items: center; gap: 6px; min-width: 0; text-align: start; }
.model-choice-label { flex: 1; min-width: 0; overflow-wrap: anywhere; }
.model-star { flex: none; display: inline-grid; place-items: center; min-height: 0; width: 24px; height: 24px; padding: 0; border: 0; border-radius: var(--radius);
  background: transparent; color: var(--muted); font-size: 14px; line-height: 1; cursor: pointer; }
.model-star:is(:hover, :focus-visible) { color: var(--accent); background: var(--accent-soft); outline: none; }
.model-star[aria-pressed="true"] { color: var(--accent); }
.model-empty { margin: 6px 10px; }
</style>
