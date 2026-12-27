<script setup lang="ts">
import {computed, inject, nextTick, ref} from "vue"
import {spoken} from "../lib/format"
import Icon from "../ui/Icon.vue"
import HistoryNode from "./HistoryNode.vue"
import {showSteps, stepsShown} from "./steps-shown"
import {tokensLabel} from "./turn-summary"
import TurnSummary from "./TurnSummary.vue"
import type {TurnNode} from "./turns"
import {ThreadKey} from "./types"

const props = defineProps<{node: TurnNode}>()
const thread = inject(ThreadKey)!

const RECENT = 8
const key = computed(() => "work:" + props.node.key)
const allKey = computed(() => "all:" + props.node.key)
// Beside the answer it follows one choice for all turns; on a narrow page each turn starts as one line above the answer.
const open = computed(() => thread.ui.folds.get(key.value) ?? (thread.wide && stepsShown.value))
const root = ref<HTMLElement>()
const all = computed(() => thread.ui.folds.get(allKey.value) ?? false)
// One hidden row would only be traded for the button.
const earlier = computed(() => props.node.work.length > RECENT + 1 ? props.node.work.length - RECENT : 0)
const time = computed(() => {
  const seconds = props.node.done.reduce((sum, done) => sum + Number(done.duration_s ?? 0), 0)
  return seconds ? spoken(seconds) : ""
})
const tokens = computed(() => tokensLabel(props.node.done)) // open, the closing line below shows them

async function toggle() {
  const next = !open.value
  if (!thread.wide) {
    thread.ui.folds.set(key.value, next)
    return
  }
  const scroller = root.value!.closest(".thread")!
  const before = root.value!.getBoundingClientRect().top
  for (const fold of [...thread.ui.folds.keys()]) if (fold.startsWith("work:")) thread.ui.folds.delete(fold)
  showSteps(next)
  await nextTick()
  scroller.scrollTop += root.value!.getBoundingClientRect().top - before // turns above changed height too
}

// Chat search opens the steps of one turn without changing the choice.
function onToggle(event: Event) {
  const shown = (event.target as HTMLDetailsElement).open
  if (shown !== open.value) thread.ui.folds.set(key.value, shown)
}
</script>

<template>
  <details ref="root" class="turn-work" :open="open" :data-all="all && earlier ? '' : undefined" @toggle="onToggle">
    <summary :title="open ? 'Hide steps' : 'Show steps'" @click.prevent="toggle">
      <span>{{ node.steps === 1 ? "1 step" : node.steps + " steps" }}</span><span v-if="time" class="muted number">{{ time }}</span><span v-if="tokens && !open" class="muted number">{{ tokens }}</span><Icon name="chevron" />
    </summary>
    <button v-if="earlier" type="button" class="turn-earlier" :aria-expanded="all" @click="thread.ui.folds.set(allKey, !all)">
      {{ all ? "Show only the latest" : `Show ${earlier} earlier` }}
    </button>
    <div class="activity turn-steps" aria-label="Tool calls and file changes">
      <HistoryNode v-for="(item, index) in node.work" :key="item.kind + item.key" :node="item" :hidden="!all && index < earlier" />
    </div>
    <TurnSummary v-for="(done, index) in node.done" :key="index" :done="done" compact />
  </details>
</template>
