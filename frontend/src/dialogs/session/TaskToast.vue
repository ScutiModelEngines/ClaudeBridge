<script setup lang="ts">
import {taskNoteState} from "./task-note"
</script>

<template>
  <div class="slow-toast row task-toast" id="task-toast" role="status" :hidden="!taskNoteState.text">
    <span class="spinner" aria-hidden="true"></span><span>{{ taskNoteState.text }}</span>
  </div>
</template>
