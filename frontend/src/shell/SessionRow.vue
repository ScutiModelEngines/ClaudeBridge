<script setup lang="ts">
import {computed, inject} from "vue"
import type {SessionRow} from "../api/types"
import {dateOf} from "../lib/format"
import {providerLabel} from "../lib/labels"
import {StoreKey, type Store} from "../store/types"
import Icon from "../ui/Icon.vue"
import {stateLabels} from "./attention"

const props = defineProps<{session: SessionRow; picked: boolean; selecting: boolean}>()
const store = inject(StoreKey) as Store
const activity = computed(() => props.session.display_activity
  ?? (props.session.last_activity == null ? "—" : dateOf(props.session.last_activity).toLocaleString()))
const tone = computed(() => ({error: "fail", idle: "ok", stopped: "stopped"} as Record<string, string>)[props.session.state] ?? "running")
</script>

<template>
  <button type="button" class="session-row" :data-session="session.id" :data-position-key="'session:' + session.id"
    :data-drop-id="session.cwd" :aria-current="session.id === store.state.activeId ? 'true' : undefined"
    :aria-pressed="selecting ? picked : undefined">
    <span class="row spread"><strong data-title>{{ session.title || "New session" }}</strong><span class="row"><span class="provider" data-provider>{{ providerLabel(session.provider, store.state.providers) ?? "—" }}</span><Icon v-show="picked" name="check" extra="session-picked" /></span></span>
    <span data-folder class="small muted mono">{{ session.cwd }}</span>
    <span class="row small muted"><span class="dot" :class="tone" aria-hidden="true"></span><span data-state>{{ stateLabels[session.state] ?? session.state ?? "Idle" }}</span><span aria-hidden="true">·</span><span data-activity>{{ activity }}</span></span>
  </button>
</template>
