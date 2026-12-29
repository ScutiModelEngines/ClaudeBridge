<script setup lang="ts">
import {computed, inject} from "vue"
import {StoreKey, type SessionMessage} from "../store/types"
import Icon from "../ui/Icon.vue"
import {turnSummary} from "./turn-summary"

const props = defineProps<{done: NonNullable<SessionMessage["done"]>; compact?: boolean}>() // compact: the time stands elsewhere
const store = inject(StoreKey)!
const view = computed(() => turnSummary(props.done, store.state.providers))
const rateTitle = (rate: string) => rate.startsWith("~") ? "Estimated from the saved times, so a little low" : undefined
const hasIcon = computed(() => Boolean(document.getElementById("i-p-" + view.value.providerId)))
</script>

<template>
  <div class="turn-done small muted">
    <p class="turn-facts">
      <span v-if="!compact"><Icon name="clock" />Replied in {{ view.time }}</span>
      <span v-if="view.tokens" title="Tokens of every step. Input includes cached input.">{{ view.tokens }}</span>
      <span v-if="view.at">{{ view.at }}</span>
      <span v-if="view.provider"><Icon v-if="hasIcon" :name="'p-' + view.providerId" />{{ view.provider }}</span>
      <span v-if="view.model">{{ view.model }}</span>
      <span v-if="view.rate" :title="rateTitle(view.rate)">{{ view.rate }}</span>
    </p>
    <ul v-if="view.answered.length" class="turn-models" aria-label="Models that answered">
      <li v-for="(each, index) in view.answered" :key="index" :title="each.full">
        <span class="turn-model">{{ each.name }}</span>
        <span v-if="each.source">{{ each.source }}</span>
        <span v-if="each.rate" class="turn-rate" :title="rateTitle(each.rate)">{{ each.rate }}</span>
        <span v-if="each.tokens" class="turn-tokens" title="Tokens of its answers. Input includes cached input.">{{ each.tokens }}</span>
      </li>
    </ul>
  </div>
</template>
