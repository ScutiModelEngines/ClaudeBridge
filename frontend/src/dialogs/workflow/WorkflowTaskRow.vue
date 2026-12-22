<script setup lang="ts">
import {computed, ref} from "vue"
import type {WorkflowChange, WorkflowTask} from "../../api/types"
import {press} from "../../ui/usePress"

const props = defineProps<{
  task: WorkflowTask
  tasks: readonly WorkflowTask[]
  wave: number
  busy: boolean
  change: (payload: WorkflowChange) => Promise<boolean>
}>()
const review = ref("")

const ready = computed(() => props.task.depends_on.every((id) => props.tasks.some((t) => t.id === id && t.status === "completed")))
const live = computed(() => ["running", "starting", "interrupted"].includes(props.task.status))
const sessionUrl = computed(() => {
  const url = new URL(location.href)
  url.searchParams.set("session", props.task.session_id ?? "")
  return url.href
})
const details = computed(() => {
  const {task} = props
  let text = "Wave " + props.wave + " · " + [task.provider || "session provider", task.model, task.effort || "session effort"].join(" / ") + " · Owns: " + task.files.join(", ")
  if (task.depends_on.length) text += " · After: " + task.depends_on.map((id) => props.tasks.find((t) => t.id === id)?.title || id).join(", ")
  if (task.result) text += "\nConfirmed edits: " + (task.result.confirmed_edits.join(", ") || "none recorded") + "\nOutside ownership: " + (task.result.outside_ownership.join(", ") || "none recorded") + "\n" + task.result.scope
  if (task.workspace_changes?.available) text += "\nGit workspace changes: " + (task.workspace_changes.files?.join(", ") || "none") + "\n" + task.workspace_changes.scope
  if (task.review) text += "\nReview: " + task.review
  return text
})

function act(event: MouseEvent, payload: WorkflowChange) {
  void press(event.currentTarget as HTMLElement, async () => {
    if (!await props.change(payload)) throw new Error("Not saved")
  })
}
</script>

<template>
  <section>
    <strong>{{ task.title }} · {{ task.status }}</strong>
    <p class="small muted" style="white-space: pre-wrap; overflow-wrap: anywhere">{{ details }}</p>
    <textarea v-if="live" v-model="review" rows="2" maxlength="4000" placeholder="Verification or review notes (optional)" :aria-label="'Verification or review notes for ' + task.title"></textarea>
    <div class="row wrap">
      <template v-if="task.status === 'pending'">
        <button v-if="ready" type="button" class="secondary" :disabled="busy" @click="act($event, {action: 'start', task_id: task.id})">Start task</button>
        <span v-else>Waiting for prerequisites</span>
      </template>
      <template v-else-if="live">
        <button type="button" class="secondary" :disabled="busy" @click="act($event, {action: 'complete', task_id: task.id, review})">Approve completion</button>
        <button type="button" class="secondary" :disabled="busy" @click="act($event, {action: 'reset', task_id: task.id})">Reset</button>
        <a v-if="task.session_id" :href="sessionUrl">Open task session</a>
      </template>
    </div>
  </section>
</template>
