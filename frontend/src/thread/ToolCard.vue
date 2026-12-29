<script setup lang="ts">
import {computed, inject, useId} from "vue"
import {diffFor, inputText, outputText} from "../lib/diff"
import Icon from "../ui/Icon.vue"
import DiffView from "./DiffView.vue"
import {resolvedTool} from "./tool-calls"
import {toolMeta} from "./tool-history"
import {ThreadKey, type CardNode} from "./types"

const props = defineProps<{node: CardNode}>()
const thread = inject(ThreadKey)!
const bodyId = useId()

const tool = computed(() => {
  const data = resolvedTool(props.node.block, props.node.info)
  const meta = toolMeta(props.node)
  const name = meta.name
  const input = data.input as {file_path?: unknown; command?: unknown} | undefined
  const diff = diffFor(name, input)
  const status = meta.status
  const path = meta.path
  const compact = String(path ?? input?.command ?? inputText(input)).replace(/\s+/g, " ").trim().slice(0, 80)
  return {
    name, input, diff, status, isPath: path !== undefined, error: !!data.is_error,
    label: diff ? compact : path ?? compact,
    output: data.complete && (!diff || data.is_error) ? outputText(data.content) : null
  }
})
const short = computed(() => tool.value.isPath ? tool.value.label.split(/[\\/]/).slice(-2).join("/") : tool.value.label)
const working = computed(() => tool.value.status === "Running" && ["requesting", "streaming"].includes(thread.session?.status ?? ""))
const open = computed(() => thread.ui.cards.has(props.node.key))

function toggle() {
  if (!thread.ui.cards.delete(props.node.key)) thread.ui.cards.add(props.node.key)
}
</script>

<template>
  <article :class="tool.diff ? 'diff-card' : 'tool-card'" :data-status="tool.status.toLowerCase()"
    :data-tool="tool.name" :data-repeat="node.repeat" :data-card-key="node.key">
    <button type="button" class="card-toggle" :aria-controls="bodyId" :aria-expanded="open" @click="toggle">
      <Icon name="chevron" extra="chevron" />
      <span v-if="working" class="spinner" aria-hidden="true"></span>
      <Icon v-else :name="tool.isPath ? 'file' : 'terminal'" />
      <strong :title="tool.name">{{ tool.name.split("__").pop() }}</strong>
      <span class="card-input mono" :title="tool.diff?.path ?? tool.label">{{ short }}</span>
      <span v-if="node.repeat > 1" class="card-repeat mono">×{{ node.repeat }}</span>
      <span class="card-end row">
        <template v-if="tool.diff">
          <span class="positive mono" :aria-label="tool.diff.added + ' additions'">+{{ tool.diff.added }}</span>
          <span class="error mono" :aria-label="tool.diff.removed + ' deletions'">−{{ tool.diff.removed }}</span>
        </template>
        <span :class="tool.diff && tool.status === 'Complete' ? 'sr-only' : 'card-status'">{{ tool.status }}</span>
      </span>
    </button>
    <div :id="bodyId" class="card-body" :hidden="!open">
      <template v-if="tool.diff">
        <DiffView v-if="tool.diff.rows.length" :diff="tool.diff" />
        <p v-else class="small muted">No line changes.</p>
      </template>
      <template v-else>
        <p class="small muted">Input</p>
        <pre tabindex="0" :aria-label="tool.name + ' input'">{{ inputText(tool.input) }}</pre>
      </template>
      <template v-if="tool.output !== null">
        <p class="small" :class="tool.error ? 'error' : 'muted'">Output</p>
        <pre tabindex="0" :aria-label="tool.name + ' output'">{{ tool.output }}</pre>
      </template>
    </div>
  </article>
</template>
