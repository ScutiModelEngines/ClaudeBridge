<script setup lang="ts">
import {ref} from "vue"
import type {WorkflowTaskFields} from "../../api/types"

const props = defineProps<{busy: boolean}>()
const emit = defineEmits<{import: [plan: WorkflowTaskFields[]]; invalid: []}>()
const plan = ref("")

function submit() {
  try {
    emit("import", JSON.parse(plan.value) as WorkflowTaskFields[])
  } catch {
    emit("invalid")
  }
}
</script>

<template>
  <form data-import @submit.prevent="submit">
    <label>JSON task array (dependencies name earlier task titles; provider and effort are optional)<textarea v-model="plan" name="plan" rows="5" required placeholder='[{"title":"Task","prompt":"Implement change","model":"sonnet","provider":"codex","effort":"medium","files":["src/file.py"],"depends_on":[]}]'></textarea></label>
    <button type="submit" class="primary" :disabled="props.busy">Import plan</button>
  </form>
</template>
