<script setup lang="ts">
import {computed, inject} from "vue"
import type {SessionRow} from "../api/types"
import {StoreKey, type Store} from "../store/types"
import Icon from "../ui/Icon.vue"
import {attention, attentionLabels} from "./attention"

const props = defineProps<{session: SessionRow}>()
const emit = defineEmits<{close: [id: string]; menu: [event: MouseEvent, id: string]}>()
const store = inject(StoreKey) as Store
const title = computed(() => store.state.byId[props.session.id]?.meta.title ?? props.session.title ?? "New session")
const current = computed(() => props.session.id === store.state.activeId)
const mark = computed(() => attention(props.session, store.state))
const badge = computed(() => (title.value.match(/[\p{L}\p{N}]/u)?.[0] ?? "•").toUpperCase())
</script>

<template>
  <div class="tab" draggable="true" :data-position-key="'tab:' + session.id" :data-drag-id="'tab:' + session.id"
    :data-drop-id="'tab:' + session.id" :data-session="session.id" :data-active="current ? 'true' : undefined"
    @contextmenu.prevent.stop="emit('menu', $event, session.id)">
    <button type="button" class="tab-select" :title="title + (session.cwd ? ' · ' + session.cwd : '')"
      :aria-label="mark ? `${title}, ${attentionLabels[mark]}` : title" :aria-current="current ? 'true' : undefined"
      @click="store.actions.select(session.id)">
      <span class="tab-badge">{{ badge }}<span v-if="mark" class="dot" :class="mark" /></span>
      <span class="tab-title">{{ title }}</span>
    </button>
    <button type="button" class="icon-button tab-close" :aria-label="'Close session ' + title" title="Close session"
      @click="emit('close', session.id)"><Icon name="close" /></button>
  </div>
</template>
