<script setup lang="ts">
import {computed, inject} from "vue"
import {spoken} from "../lib/format"
import HistoryNode from "./HistoryNode.vue"
import TurnSummary from "./TurnSummary.vue"
import type {TurnNode} from "./turns"
import {ThreadKey} from "./types"

const props = defineProps<{node: TurnNode}>()
const thread = inject(ThreadKey)!

const RECENT = 8
const key = computed(() => "work:" + props.node.key)
const allKey = computed(() => "all:" + props.node.key)
// Beside the answer it is open; on a narrow page it is one line above it.
const open = computed(() => thread.ui.folds.get(key.value) ?? thread.wide)
const all = computed(() => thread.ui.folds.get(allKey.value) ?? false)
// One hidden row would only be traded for the button.
const earlier = computed(() => props.node.work.length > RECENT + 1 ? props.node.work.length - RECENT : 0)
const time = computed(() => {
  const seconds = props.node.done.reduce((sum, done) => sum + Number(done.duration_s ?? 0), 0)
  return seconds ? spoken(seconds) : ""
})
</script>

<template>
  <details class="turn-work" :open="open" :data-all="all && earlier ? '' : undefined">
    <summary @click.prevent="thread.ui.folds.set(key, !open)">
      <span>{{ node.steps === 1 ? "1 step" : node.steps + " steps" }}</span><span class="muted number">{{ time }}</span>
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
