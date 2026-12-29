<script setup lang="ts">
import {ref} from "vue"
import HistoryNode from "./HistoryNode.vue"
import TurnAsk from "./TurnAsk.vue"
import TurnSummary from "./TurnSummary.vue"
import TurnWork from "./TurnWork.vue"
import type {TurnNode} from "./turns"

defineProps<{node: TurnNode}>()
const pinned = ref(0) // height of the heading, so the steps stick right under it
</script>

<template>
  <section class="turn" :style="{'--pinned': pinned + 'px'}" :data-turn-key="node.key">
    <TurnAsk v-if="node.ask" :node="node.ask" @pinned="pinned = $event" />
    <div v-if="node.answer.length || node.work.length" class="turn-body">
      <div class="turn-answer">
        <template v-for="item in node.answer" :key="item.kind + item.key">
          <HistoryNode :node="item" />
          <TurnSummary v-if="!node.work.length && item.kind === 'message' && !item.caret && item.message.done" :done="item.message.done" />
        </template>
      </div>
      <TurnWork v-if="node.work.length" :node="node" />
    </div>
  </section>
</template>
