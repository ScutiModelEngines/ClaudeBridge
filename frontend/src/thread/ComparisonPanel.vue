<script setup lang="ts">
import {computed, inject, onMounted, onUnmounted, reactive, ref, watch} from "vue"
import type {Store} from "../store/types"
import {StoreKey} from "../store/types"
import {availableModels, providerChoices, type Choice} from "../lib/choices"
import {elapsed, money, shortCount} from "../lib/format"
import {copyText} from "../ui/clipboard"
import Icon from "../ui/Icon.vue"
import SelectMenu from "../ui/SelectMenu.vue"
import {toastError} from "../ui/toasts"
import AppDialog from "../ui/AppDialog.vue"
import {press} from "../ui/usePress"
import {comparableAnswers, textOf, useComparison, type ComparisonArm, type Destination, type DestinationPreview} from "./comparison"

// Self-contained: opened by the `bridge:compare` window event (the "Compare answers" action in This chat),
// takes the open chat from the injected store, and reads and writes through its own comparison calls.
const store = inject(StoreKey) as Store
const comparison = useComparison()
const open = ref(false)
const mode = ref<"existing" | "live">("existing")
const mounted = ref(false)

function showComparison() {
  mounted.value = true
  open.value = true
}
onMounted(() => window.addEventListener("bridge:compare", showComparison))
onUnmounted(() => window.removeEventListener("bridge:compare", showComparison))

const sessionId = computed(() => store.state.activeId)
const session = computed(() => store.state.byId[sessionId.value ?? ""])
const answers = computed(() => comparableAnswers(session.value?.messages ?? []))
const chosenPair = reactive<{left: string; right: string}>({left: "", right: ""})
const prompt = ref("")
const destinations = reactive<{left: Destination; right: Destination}>({
  left: {provider: "", model: ""}, right: {provider: "", model: ""},
})
const preview = ref<DestinationPreview[] | null>(null)
const copied = ref("")

// Start on the newest two answers; the newest is the one a reader is looking at.
watch(answers, (list) => {
  if (list.length >= 2) {
    if (!chosenPair.left) chosenPair.left = list[0].id
    if (!chosenPair.right) chosenPair.right = list.find((answer) => answer.id !== chosenPair.left)?.id ?? ""
  }
}, {immediate: true})

const providers = computed(() => store.state.providers)
function providerOptions(): Choice[] {
  const current = session.value?.meta.provider ?? ""
  return providerChoices(providers.value, current)
}
function modelOptions(provider: string, selected: string): Choice[] {
  return availableModels(providers.value, provider, selected || undefined).options
}
function seedLive() {
  const meta = session.value?.meta ?? {}
  const provider = meta.provider ?? providers.value[0]?.id ?? ""
  const {value} = availableModels(providers.value, provider, meta.model)
  destinations.left = {provider, model: value}
  const other = providers.value.find(({id}) => id !== provider) ?? providers.value[0]
  const otherModel = availableModels(providers.value, other?.id ?? provider).value
  destinations.right = {provider: other?.id ?? provider, model: otherModel}
  prompt.value = prompt.value || lastPrompt()
}
function lastPrompt(): string {
  const messages = session.value?.messages ?? []
  for (let at = messages.length - 1; at >= 0; at--) {
    if (messages[at].role === "user") return textOf(messages[at])
  }
  return ""
}

watch(mode, (value) => { if (value === "live" && !destinations.left.provider) seedLive() })

const canCompareExisting = computed(() => Boolean(chosenPair.left && chosenPair.right && chosenPair.left !== chosenPair.right))
const canCompareLive = computed(() => Boolean(prompt.value.trim() && destinations.left.provider && destinations.right.provider))

async function compareExisting() {
  if (!sessionId.value) return
  if (!(await comparison.existing(sessionId.value, chosenPair.left, chosenPair.right))) {
    toastError(comparison.state.problem ?? "Those answers could not be compared.")
    return
  }
  fillFromMessages()
}

// Existing answers show their text from the chat rows, since the server returns only their ids and metadata.
function fillFromMessages() {
  const view = comparison.state.view
  if (!view) return
  for (const arm of view.arms) {
    const message = (session.value?.messages ?? []).find((item) => item.message_id === arm.message_id)
    if (message && !arm.text) arm.text = textOf(message)
  }
}

async function previewLive() {
  if (!canCompareLive.value) return
  const arms = await comparison.preview(prompt.value, [destinations.left, destinations.right])
  if (!arms) { toastError(comparison.state.problem ?? "Could not prepare the comparison."); return }
  preview.value = arms
}

async function startLive() {
  if (!(await comparison.start(sessionId.value, prompt.value, [destinations.left, destinations.right]))) {
    toastError(comparison.state.problem ?? "The comparison could not start.")
  }
  preview.value = null
}

async function stopArm(arm: ComparisonArm) {
  await comparison.stop(arm.id)
}
async function retryArm(arm: ComparisonArm) {
  await comparison.retry(arm.id)
}

async function copyArm(arm: ComparisonArm) {
  try {
    await copyText(arm.text)
    copied.value = arm.id
    setTimeout(() => { copied.value = "" }, 2000)
  } catch (failure) {
    toastError(failure)
  }
}

// Continue from one answer: its text goes on the clipboard to paste, so the original conversation stays as it is.
async function continueFrom(arm: ComparisonArm) {
  if (!arm.text.trim()) return
  try {
    await copyText(`Continuing from this answer:\n\n${arm.text}`)
    copied.value = arm.id
    setTimeout(() => { copied.value = "" }, 2000)
  } catch (failure) {
    toastError(failure)
  }
}


function armCost(arm: ComparisonArm): string {
  if (arm.cost_known && arm.cost_usd != null) return money(arm.cost_usd)
  return "unknown"
}

async function stop(button: HTMLElement, arm: ComparisonArm) {
  await press(button, () => stopArm(arm), {tip: "Stopped", failTip: "Stop failed"})
}
async function retry(button: HTMLElement, arm: ComparisonArm) {
  await press(button, () => retryArm(arm), {lazy: true, loading: "Retrying", done: "Running", fail: "Retry failed"})
}

watch(open, (value) => { mounted.value = value; if (!value) { void comparison.discard(); preview.value = null } }, {immediate: true})
</script>

<template>
  <AppDialog id="comparison-dialog" :size="'large'" labelledby="comparison-title" :open="open" @close="open = false">
    <template v-if="mounted">
      <div class="row spread">
        <h2 id="comparison-title">Compare answers</h2>
        <button type="button" class="icon-button modal-close" data-close="comparison-dialog" aria-label="Close" title="Close" autofocus @click="open = false"><Icon name="close" /></button>
      </div>

      <div v-if="!comparison.state.view" class="two-ways">
        <div class="segments" role="tablist" aria-label="How to compare">
          <button type="button" role="tab" :aria-selected="mode === 'existing'" :tabindex="mode === 'existing' ? 0 : -1" @click="mode = 'existing'">Existing answers</button>
          <button type="button" role="tab" :aria-selected="mode === 'live'" :tabindex="mode === 'live' ? 0 : -1" @click="mode = 'live'">Two live answers</button>
        </div>

        <section v-if="mode === 'existing'" aria-label="Pick two answers" class="compare-pick">
          <p class="small muted">Two answers this chat already holds. No provider is called.</p>
          <p v-if="answers.length < 2" class="small muted">This chat has fewer than two answers to compare yet.</p>
          <div v-else class="compare-choice">
            <div v-for="side in (['left', 'right'] as const)" :key="side" class="versus-side">
              <span class="versus-label">{{ side === 'left' ? 'First answer' : 'Second answer' }}</span>
              <div class="versus-list" role="radiogroup" :aria-label="side === 'left' ? 'First answer' : 'Second answer'">
                <button v-for="answer in answers" :key="answer.id" type="button" role="radio"
                  class="versus-row" :aria-checked="chosenPair[side] === answer.id"
                  :disabled="side === 'right' && answer.id === chosenPair.left"
                  @click="chosenPair[side] = answer.id">
                  <span class="versus-model">{{ answer.model || "Answer" }}</span>
                  <span class="versus-excerpt">{{ answer.text.slice(0, 120) }}{{ answer.text.length > 120 ? "…" : "" }}</span>
                </button>
              </div>
            </div>
          </div>
          <div class="dialog-actions">
            <button type="button" class="primary" :disabled="!canCompareExisting || comparison.state.busy" :aria-busy="comparison.state.busy" @click="compareExisting">Compare</button>
          </div>
        </section>

        <section v-else aria-label="Two live answers" class="compare-live">
          <p class="small muted">One frozen prompt, two isolated and tool-free runs. Each arm streams on its own and can be stopped or retried.</p>
          <label class="compare-prompt">Prompt
            <textarea v-model="prompt" rows="4" aria-label="Prompt to compare" placeholder="The request both models answer"></textarea>
          </label>
          <div class="versus-arms">
            <div v-for="side in (['left', 'right'] as const)" :key="side" class="versus-side">
              <span class="versus-label">{{ side === 'left' ? 'Arm A' : 'Arm B' }}</span>
              <SelectMenu :aria-label="`Arm ${side === 'left' ? 'A' : 'B'} provider`" :options="providerOptions()" :value="destinations[side].provider"
                @update:value="destinations[side].provider = $event; destinations[side].model = availableModels(providers, $event).value" />
              <SelectMenu :aria-label="`Arm ${side === 'left' ? 'A' : 'B'} model`" :options="modelOptions(destinations[side].provider, destinations[side].model)"
                :value="destinations[side].model" @update:value="destinations[side].model = $event" />
            </div>
          </div>
          <ul v-if="preview" class="compare-preview" aria-label="Before dispatch">
            <li v-for="arm in preview" :key="arm.label">
              <strong>{{ arm.label }}</strong>
              <span class="small muted">{{ arm.isolated ? arm.context : "Cannot be isolated" }}</span>
              <span class="small muted">Charge: {{ arm.charge }}</span>
            </li>
          </ul>
          <div class="dialog-actions">
            <button type="button" class="secondary" :disabled="!canCompareLive" @click="previewLive">Preview</button>
            <button type="button" class="primary" :disabled="!canCompareLive || comparison.state.busy" :aria-busy="comparison.state.busy" @click="startLive">Run both</button>
          </div>
        </section>
      </div>

      <div v-else class="compare-view">
        <p class="compare-shared"><span class="small muted">Shared prompt</span> {{ comparison.state.view.prompt }}</p>
        <div class="compare-columns">
          <article v-for="arm in comparison.state.view.arms" :key="arm.id" class="compare-arm" :data-state="arm.state">
            <header>
              <span class="arm-name">{{ arm.label }}</span>
              <span class="small muted">{{ arm.state }}</span>
              <span v-if="arm.duration_s != null" class="small muted mono">{{ elapsed(arm.duration_s) }}</span>
            </header>
            <p v-if="arm.error" class="small error" role="alert">{{ arm.error }}</p>
            <div class="arm-answer">{{ arm.text || (arm.state === 'running' ? '…' : '') }}</div>
            <footer class="row">
              <span class="small muted">{{ shortCount(arm.output_tokens ?? 0) }} out · {{ armCost(arm) }}</span>
              <button v-if="arm.state === 'running'" type="button" class="icon-button" aria-label="Stop this arm" title="Stop" @click="stop($event.currentTarget as HTMLElement, arm)"><Icon name="stop" /></button>
              <button v-else type="button" class="icon-button" aria-label="Retry this arm" title="Retry" @click="retry($event.currentTarget as HTMLElement, arm)"><Icon name="retry" /></button>
              <button type="button" class="icon-button" aria-label="Copy this answer" title="Copy" @click="copyArm(arm)"><Icon name="copy" /></button>
              <button type="button" class="icon-button" :aria-label="copied === arm.id ? 'Copied to continue' : 'Continue from this answer'" title="Continue from this answer" @click="continueFrom(arm)"><Icon name="fork" /></button>
            </footer>
          </article>
        </div>
        <div class="dialog-actions">
          <button type="button" @click="comparison.discard()">Close</button>
        </div>
      </div>
    </template>
  </AppDialog>
</template>
