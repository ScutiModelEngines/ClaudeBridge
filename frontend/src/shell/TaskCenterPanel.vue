<script setup lang="ts">
import {computed, inject, onMounted, onUnmounted, ref, shallowRef} from "vue"
import type {WorkflowTask} from "../api/types"
import {StoreKey, TransportKey} from "../store/types"
import {askConfirm} from "../ui/dialogs"
import AppDialog from "../ui/AppDialog.vue"
import Icon from "../ui/Icon.vue"
import {toastError} from "../ui/toasts"
import {activity, jobs, phase, phases, type Job} from "./task-center"

const store = inject(StoreKey)!
const api = inject(TransportKey)!
const open = ref(false), loading = ref(false), incomplete = ref(false)
const filter = ref(""), status = ref(""), now = ref(Date.now()/1000)
const workflows = shallowRef(new Map<string, WorkflowTask[]>())
const rows = computed(() => jobs(store.state.sessions, workflows.value))
const groups = computed(() => phases.filter(p => !status.value || status.value === p).map(name => ({
  name, items: rows.value.filter(job => phase(job) === name &&
    (job.session?.cwd || job.task?.cwd || "").toLowerCase().includes(filter.value.trim().toLowerCase()))
})).filter(g => g.items.length))
let timer: ReturnType<typeof setInterval>
let generation = 0
async function refresh() {
  const token = ++generation
  loading.value = true
  const next = new Map<string, WorkflowTask[]>()
  let failed = false
  const sessions = [...store.state.sessions]
  while (sessions.length && generation === token) {
    await Promise.all(sessions.splice(0, 4).map(async row => {
      try { next.set(row.id, await api.getWorkflow(row.id)) }
      catch { failed = true }
    }))
  }
  if (token !== generation) return
  workflows.value = next
  incomplete.value = failed
  loading.value = false
}
function show() {
  open.value = true
  void refresh()
  clearInterval(timer)
  timer = setInterval(() => { now.value = Date.now()/1000 }, 1000)
}
let recover = false
function visit(job: Job, resume = false) {
  store.actions.select(job.session?.id ?? job.owner)
  recover = resume
  open.value = false
}
function closed() {
  clearInterval(timer)
  generation++
  if (recover) window.dispatchEvent(new Event("bridge:recovery"))
  recover = false
}
function stop(job: Job) {
  void askConfirm({title: "Stop this task?", text: job.task?.title || job.session?.title || "Current run", label: "Stop",
    run: async () => {
      try {
        if (job.task) await api.changeWorkflow(job.owner, {action: "stop", task_id: job.task.id})
        else if (job.session) await api.stop(job.session.id)
        await refresh()
      } catch (error) { toastError(error) }
    }})
}
onMounted(() => window.addEventListener("bridge:tasks", show))
onUnmounted(() => { clearInterval(timer); window.removeEventListener("bridge:tasks", show) })
</script>

<template>
  <AppDialog v-model:open="open" size="large" labelledby="task-title" @close="closed">
    <div class="row spread">
      <h2 id="task-title">Task center</h2>
      <button class="icon-button" aria-label="Close" @click="open = false"><Icon name="close" /></button>
    </div>
    <div class="row filters">
      <input v-model="filter" autofocus placeholder="Filter by project folder" aria-label="Project folder" />
      <select v-model="status" aria-label="Task status"><option value="">All states</option><option v-for="p in phases" :key="p">{{ p }}</option></select>
      <button class="icon-button" aria-label="Refresh tasks" :disabled="loading" @click="refresh"><span v-if="loading" class="spinner" /><Icon v-else name="retry" /></button>
    </div>
    <p v-if="incomplete" role="status">Some workflows could not be loaded. Refresh to retry.</p>
    <div v-if="open" class="jobs">
      <p v-if="!groups.length && !loading">No matching tasks.</p>
      <section v-for="group in groups" :key="group.name">
        <h3>{{ group.name }} · {{ group.items.length }}</h3>
        <div v-for="job in group.items" :key="job.owner + ':' + job.task?.id" class="row job">
          <button class="visit" @click="visit(job)">
            {{ job.task?.title || job.session?.title || 'Untitled chat' }}
            <small>{{ job.session?.cwd || job.task?.cwd }}</small>
            <small>{{ activity(job, now, job.session?.id === store.state.activeId ? store.state.byId[job.session.id]?.connection : undefined) }}</small>
          </button>
          <button v-if="group.name === 'Interrupted' && job.session" @click="visit(job, true)">Inspect recovery</button>
          <button v-if="group.name === 'Running' || job.session?.state === 'waiting_permission'" @click="stop(job)">Stop</button>
        </div>
      </section>
    </div>
  </AppDialog>
</template>

<style scoped>
.filters { flex-wrap: wrap; margin-block: 12px }
.filters input { min-width: 0; flex: 1 1 160px }
.jobs { overflow: auto; scrollbar-gutter: stable }
.job { border-bottom: 1px solid var(--edge); padding-block: 6px }
.visit { flex: 1; min-width: 0; text-align: left; overflow-wrap: anywhere; white-space: normal }
small { display: block; color: var(--muted) }
h3 { margin-top: 16px }
</style>
