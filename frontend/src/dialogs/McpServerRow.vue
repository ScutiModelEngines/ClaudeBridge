<script setup lang="ts">
import {computed} from "vue"
import type {McpServer} from "../api/types"
import {checkedText, phaseText, reasonText, type HealthRow} from "../app/mcp-health"
import Icon from "../ui/Icon.vue"

const props = defineProps<{server: McpServer; saving: boolean; detailsOpen: boolean; health: HealthRow | null}>()
const emit = defineEmits<{toggle: [event: Event]; details: [event: Event]; edit: []; check: []}>()

const status = computed(() => {
  const row = props.health
  if (!row) return ""
  const reason = row.phase === "failed" || row.phase === "unverified" ? reasonText(row.reason) : null
  const when = row.phase === "checking" ? "" : checkedText(row.checked_at)
  return [phaseText(row.phase), reason, when].filter(Boolean).join(" · ")
})
</script>

<template>
  <li class="mcp-row row spread" :data-id="server.id">
    <div class="mcp-info">
      <strong class="mcp-name">{{ server.name }}</strong>
      <p class="mcp-desc small muted">{{ server.description }}</p>
      <p class="mcp-problem small" :class="server.enabled ? 'error' : 'muted'" :hidden="!server.problem">{{ server.problem ?? "" }}</p>
      <p v-if="status" class="mcp-health small" :data-state="health?.phase" role="status">{{ status }}</p>
      <p v-else-if="server.enabled" class="mcp-health small muted" data-state="unchecked">Not checked</p>
      <p v-if="(server.accounts?.length ?? 0) > 1" class="small muted">{{ server.accounts!.length }} accounts · {{ server.strategy === "round-robin" ? "Round-robin" : "Priority" }}<template v-if="server.next_account"> · next: {{ server.next_account }}</template></p>
      <p v-if="server.timeout_ms" class="small muted">Execution timeout: {{ server.timeout_ms / 1000 }}s</p>
      <details v-if="server.descriptors?.length" class="small muted" :open="detailsOpen" @toggle="emit('details', $event)">
        <summary>Estimated descriptor tokens: {{ server.descriptor_tokens }}</summary>
        <ul>
          <li v-for="tool in server.descriptors" :key="tool.name">{{ tool.name }}: ~{{ tool.estimated_tokens }} tokens{{ tool.large ? " (large — review if unused)" : "" }}</li>
        </ul>
      </details>
    </div>
    <button v-if="server.group === 'own'" type="button" class="icon-button" :aria-label="`Edit ${server.name}`" title="Edit" @click="emit('edit')"><Icon name="edit" /></button>
    <button type="button" class="icon-button mcp-check" :disabled="!server.enabled || health?.phase === 'checking'"
      :aria-busy="health?.phase === 'checking' ? 'true' : 'false'"
      :aria-label="health?.phase === 'checking' ? `Checking ${server.name}` : `Check ${server.name}`"
      :title="health?.phase === 'checking' ? 'Checking…' : 'Check connection'"
      @click="emit('check')"><Icon v-if="health?.phase !== 'checking'" name="pulse" /><span v-else class="spinner" aria-hidden="true"></span></button>
    <label class="mcp-switch">
      <input type="checkbox" role="switch" :checked="server.enabled" :aria-label="`Enable ${server.name}`"
        :aria-busy="saving ? 'true' : 'false'" @change="emit('toggle', $event)">
      <span class="mcp-switch-thumb"></span>
      <span class="spinner" aria-hidden="true" :hidden="!saving"></span>
    </label>
  </li>
</template>
