<script setup lang="ts">
import {computed, onUnmounted, ref} from "vue"
import {elapsed, money} from "../lib/format"
import {providerLabel} from "../lib/labels"
import {useDialogs} from "../ui/dialogs"
import Icon from "../ui/Icon.vue"
import {useActiveSession} from "./useActiveSession"

const {store, session} = useActiveSession()
const dialogs = useDialogs()
const expanded = ref(false)
const now = ref(Date.now())
const clock = setInterval(() => { now.value = Date.now() }, 1000)
onUnmounted(() => clearInterval(clock))

const reports = [["review", "Review"], ["audit", "Audit"], ["board", "Board"], ["analytics", "Analytics"]] as const
const provider = computed(() => providerLabel(session.value?.meta.provider ?? "", store.state.providers) || "—")
// Claude Code prices every answer at Anthropic's rates, which means nothing for Codex or a router.
const priced = computed(() => session.value?.meta.provider === "claude" ? session.value.usage : null)
const time = computed(() => {
  const target = session.value
  if (!target) return "—"
  const started = target.startedAt ?? target.startingAt
  return elapsed(started != null ? Math.max(0, now.value - started) / 1000 : target.usage.duration_s)
})
</script>

<template>
  <button id="session-status-toggle" type="button" class="session-status-toggle row" :aria-expanded="expanded"
    aria-controls="session-status" @click="expanded = !expanded">Session details <Icon name="down" /></button>
  <section id="session-status" class="status-band" aria-label="Session status">
    <div class="row wrap">
      <span id="band-mode" class="status-mode">{{ provider }}</span>
      <span>Cost <strong id="total-cost" class="number">{{ money(priced?.cost_usd) }}</strong></span>
      <span>Last cost <strong id="last-cost" class="number">{{ money(priced?.last_cost_usd) }}</strong></span>
      <span>Elapsed <strong id="elapsed" class="number">{{ time }}</strong></span>
    </div>
    <nav class="row" aria-label="Session reports">
      <button v-for="[kind, label] in reports" :key="kind" type="button" :data-report="kind" @click="dialogs.open('info', kind)">{{ label }}</button>
    </nav>
  </section>
</template>
