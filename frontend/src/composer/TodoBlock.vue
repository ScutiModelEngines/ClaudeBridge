<script setup lang="ts">
import {computed} from "vue"
import Icon from "../ui/Icon.vue"
import {useActiveSession} from "./useActiveSession"

const {session} = useActiveSession()
const complete = (status: string) => status === "completed" || status === "done"
// A list with nothing open is not shown.
const tasks = computed(() => {
  const all = session.value?.todos ?? []
  return all.some((task) => !complete(task.status)) ? all : []
})
const done = computed(() => tasks.value.filter((task) => complete(task.status)).length)
const rows = computed(() => tasks.value.map(({content, status}) => {
  if (complete(status)) return {content, state: "done", icon: "check", tone: "positive", label: "Done"}
  if (status === "in_progress") return {content, state: "active", icon: "clock", tone: "role-icon", label: "In progress"}
  return {content, state: "pending", icon: "circle", tone: "muted", label: "Pending"}
}))
</script>

<template>
  <section id="todo" class="todo-block" aria-labelledby="todo-heading" :hidden="!tasks.length">
    <div class="row spread"><h2 id="todo-heading">Tasks</h2><span id="todo-count" class="small muted">{{ done }} of {{ tasks.length }} done</span></div>
    <progress id="todo-progress" aria-label="Tasks completed" :max="tasks.length || 1" :value="done" />
    <ul>
      <li v-for="(row, index) in rows" :key="index" :data-state="row.state">
        <Icon :name="row.icon" :extra="row.tone" /><span>{{ row.content }}</span><span class="todo-state">{{ row.label }}</span>
      </li>
    </ul>
  </section>
</template>
