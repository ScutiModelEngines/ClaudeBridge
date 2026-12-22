<script setup lang="ts">
import {computed, inject, onUnmounted, ref, watch} from "vue"
import {spoken} from "../lib/format"
import {modelLabel, providerLabel} from "../lib/labels"
import {StoreKey, type SessionState} from "../store/types"
import Icon from "../ui/Icon.vue"
import {speedLabel} from "./turn-summary"

const props = defineProps<{session: SessionState | undefined}>()

const store = inject(StoreKey)!
const done = (status: string) => status === "completed" || status === "done"
const shorten = (text: unknown, limit: number) => String(text ?? "").replace(/\s+/g, " ").trim().slice(0, limit)

function toolLabel(name: string, input: unknown): string {
  const data = (input ?? {}) as Record<string, unknown>
  if (/^(Bash|PowerShell)$/.test(name)) return "Running " + shorten(data.command, 48)
  const target = String(data.file_path ?? data.pattern ?? data.description ?? "").split(/[\\/]/).pop()
  return name + " " + shorten(target, 40)
}

const view = computed(() => {
  const session = props.session
  const waiting = session?.status === "waiting_permission" || !!session?.pendingPermission
  const working = waiting || ["requesting", "streaming"].includes(session?.status ?? "")
  const background = !!session?.backgroundTasks
  const tasks = session?.todos ?? []
  const openTasks = tasks.some((task) => !done(task.status))
  const tool = [...session?.tools?.values() ?? []].reverse()
    .find((entry) => entry.name && !entry.complete && (entry.started ?? 0) >= (session?.startedAt ?? 0))
  const speed = session?.speed
  const rate = speed?.tokens_per_s != null && (!session?.route || session.route.model === speed.model) ? ` · ${speedLabel(speed)}` : ""
  const {provider = "", model = ""} = session?.meta ?? {}
  const providers = store.state.providers
  // FreeRouter names its source and model; other providers the model that answers, or the chosen one until then.
  const route = !working ? "" : session?.route ? ` · ${session.route.source} · ${session.route.model}${rate}`
    : provider ? ` · ${providerLabel(provider, providers)} · ${speed?.model || modelLabel(providers, provider, model)}${rate}` : ""
  const head = waiting ? "Waiting for permission"
    : working ? (tool?.name ? toolLabel(tool.name, tool.input) : "Working")
    : background ? "Background work in progress" : `Tasks · ${tasks.filter((task) => done(task.status)).length} of ${tasks.length} done`
  return {
    openTasks, label: head + route, busy: working || background, hidden: !working && !background && !openTasks,
    since: working ? tool?.started ?? session?.startedAt ?? session?.startingAt ?? null : null
  }
})

const now = ref(Date.now())
let timer: ReturnType<typeof setInterval> | undefined
watch(() => view.value.since != null && !view.value.hidden, (ticking) => {
  clearInterval(timer)
  now.value = Date.now()
  if (ticking) timer = setInterval(() => { now.value = Date.now() }, 1000)
}, {immediate: true})
watch(() => view.value.since, () => { now.value = Date.now() })
onUnmounted(() => clearInterval(timer))

const chosen = ref<boolean>()
const open = computed(() => view.value.openTasks && (chosen.value ?? true))
function toggle() {
  if (view.value.openTasks) chosen.value = !open.value
}
</script>

<template>
  <details id="live" class="live" :hidden="view.hidden" :open="open" :data-tasks="view.openTasks" :data-busy="view.busy">
    <summary @click.prevent="toggle">
      <svg class="icon live-bridge" aria-hidden="true"><use href="#i-bridge" /><use href="#i-bridge" class="live-bridge-trace" /></svg>
      <span id="live-label">{{ view.label }}</span>
      <span class="small muted mono" id="live-time">{{ view.since != null ? spoken((now - view.since) / 1000) : "" }}</span>
      <Icon name="chevron" extra="chevron" />
    </summary>
    <slot />
  </details>
</template>
