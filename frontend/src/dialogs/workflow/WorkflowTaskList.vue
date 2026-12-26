<script setup lang="ts">
import {computed} from "vue"
import type {WorkflowChange, WorkflowTask} from "../../api/types"
import WorkflowTaskRow from "./WorkflowTaskRow.vue"

const props = defineProps<{
  tasks: readonly WorkflowTask[]
  busy: boolean
  awaited?: number // placeholders while the tasks load
  change: (payload: WorkflowChange) => Promise<boolean>
}>()
defineEmits<{create: []}>()

const waves = computed(() => {
  const found = new Map<string, number>()
  for (const task of props.tasks) found.set(task.id, 1 + Math.max(0, ...task.depends_on.map((id) => found.get(id) ?? 0)))
  return found
})
</script>

<template>
  <div data-tasks>
    <template v-if="awaited">
      <span class="sr-only" role="status">Loading tasks…</span>
      <section v-for="n in awaited" :key="n" aria-hidden="true">
        <strong><span class="skeleton-value" /></strong><p class="small"><span class="skeleton-value" /></p>
        <div class="row wrap"><button type="button" class="secondary" disabled><span class="skeleton-value workflow-loading" /></button></div>
      </section>
    </template>
    <div v-else-if="!tasks.length" class="workflow-empty">
      <svg viewBox="0 0 160 124" width="176" aria-hidden="true">
        <path class="rail" d="M22 24v78" /><circle class="dot" cx="22" cy="24" r="4" /><circle class="dot" cx="22" cy="62" r="4" /><circle class="dot" cx="22" cy="100" r="4" />
        <g class="card c1"><rect x="40" y="8" width="108" height="32" rx="7" /><circle cx="56" cy="24" r="5" /><path d="M68 20h54M68 28h34" /></g>
        <g class="card c2"><rect x="40" y="46" width="108" height="32" rx="7" /><circle cx="56" cy="62" r="5" /><path d="M68 58h46M68 66h26" /></g>
        <g class="card c3"><rect x="40" y="84" width="108" height="32" rx="7" /><circle cx="56" cy="100" r="5" /><path d="M68 96h58M68 104h40" /></g>
      </svg>
      <p class="small">Nothing planned yet. Tasks run in waves, each after its prerequisites.</p>
      <button type="button" class="secondary" @click="$emit('create')">Create task</button>
    </div>
    <WorkflowTaskRow v-for="task in tasks" :key="task.id" :task="task" :tasks="tasks" :wave="waves.get(task.id) ?? 1" :busy="busy" :change="change" />
  </div>
</template>
