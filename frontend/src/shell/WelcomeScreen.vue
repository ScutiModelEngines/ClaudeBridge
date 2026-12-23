<script setup lang="ts">
import {onMounted, ref} from "vue"
import {useDialogs} from "../ui/dialogs"
import Icon from "../ui/Icon.vue"
import NotificationBell from "../ui/NotificationBell.vue"
import ThemeButton from "../ui/ThemeButton.vue"
import {underline} from "./underline"

const emit = defineEmits<{
  "stop-bridge": [button: HTMLButtonElement]
  "restart-bridge": [button: HTMLButtonElement]
  "update-bridge": [button: HTMLButtonElement]
}>()
const dialogs = useDialogs()
const root = ref<HTMLElement>()
const card = ref<HTMLElement>()
const bar = ref<HTMLElement>()
const stop = ref<HTMLButtonElement>()
const restart = ref<HTMLButtonElement>()
const update = ref<HTMLButtonElement>()
let line: ReturnType<typeof underline> | undefined
onMounted(() => {
  line = underline(bar.value!, () => [...root.value!.querySelectorAll<HTMLElement>(":scope > .icon-button")])
})

defineExpose({card})
</script>

<template>
  <section ref="root" class="welcome" id="welcome" aria-labelledby="welcome-heading" data-slide=""
    @pointermove="line?.move($event)" @pointerleave="line?.leave()">
    <div ref="card" class="welcome-card">
      <Icon name="bridge" extra="welcome-mark" />
      <h2 id="welcome-heading">What are you working on?</h2>
      <p class="muted">Choose a folder and a model. Each session opens in its own tab, so you can keep several going.</p>
      <div id="welcome-form"><slot /></div>
    </div>
    <button ref="stop" type="button" class="icon-button stop-bridge" aria-label="Stop bridge" title="Stop bridge"
      @click="emit('stop-bridge', stop!)"><Icon name="power" /></button>
    <button ref="restart" type="button" class="icon-button restart-bridge" aria-label="Restart bridge" title="Restart bridge"
      @click="emit('restart-bridge', restart!)"><Icon name="retry" /></button>
    <button ref="update" type="button" class="icon-button update-bridge" aria-label="Update ClaudeBridge" title="Update ClaudeBridge"
      @click="emit('update-bridge', update!)"><Icon name="update" /></button>
    <button type="button" class="icon-button welcome-mcp" id="welcome-mcp" aria-label="MCP servers" title="MCP servers"
      @click="dialogs.open('mcp')"><Icon name="plug" /></button>
    <button type="button" class="icon-button welcome-providers" id="welcome-providers" aria-label="Connections"
      title="Connections" @click="dialogs.open('connections')"><Icon name="key" /></button>
    <ThemeButton />
    <NotificationBell />
    <span ref="bar" class="bar-indicator" data-edge="bottom" aria-hidden="true" />
  </section>
</template>
