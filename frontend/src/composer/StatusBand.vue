<script setup lang="ts">
import {computed, onUnmounted, ref} from "vue"
import {elapsed, money} from "../lib/format"
import {useDialogs} from "../ui/dialogs"
import {reports} from "./reports"
import {useActiveSession} from "./useActiveSession"

const {session} = useActiveSession()
const dialogs = useDialogs()
const now = ref(Date.now())
const clock = setInterval(() => { now.value = Date.now() }, 1000)
onUnmounted(() => clearInterval(clock))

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
  <div id="session-status" class="status-band row" role="group" aria-label="Session status">
    <button v-for="[kind, label] in reports" :key="kind" type="button" :data-report="kind" @click="dialogs.open('info', kind)">{{ label }}</button>
    <span v-if="priced?.cost_usd != null" class="number" :title="'Last answer ' + money(priced.last_cost_usd)">{{ money(priced.cost_usd) }}</span>
    <span v-if="session" id="elapsed" class="number" title="Elapsed">{{ time }}</span>
  </div>
</template>
