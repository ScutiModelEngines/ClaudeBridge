<script setup lang="ts">
import {computed, onBeforeUnmount, ref, useId} from "vue"
import Icon from "./Icon.vue"
import {clearNotifications, readNotifications, toastState} from "./toasts"

const id = useId()
const open = ref(false)
const presses = ref(0)
const shakes = computed(() => toastState.arrivals + presses.value)
const badge = computed(() => toastState.unread > 9 ? "9+" : String(toastState.unread))
const label = computed(() => toastState.unread ? `Notifications, ${toastState.unread} new` : "Notifications")
const timeOf = (at: number) => new Date(at).toLocaleTimeString(undefined, {hour: "numeric", minute: "2-digit"})

function onToggle(event: ToggleEvent) {
  open.value = event.newState === "open"
  readNotifications(open.value)
}
onBeforeUnmount(() => { if (open.value) readNotifications(false) })
</script>

<template>
  <div class="bell" :data-empty="toastState.notifications.length ? undefined : ''">
    <button type="button" class="icon-button" :popovertarget="id" :aria-expanded="open" :aria-label="label" title="Notifications" @click="presses++">
      <!-- A new key mounts the icon again, which plays the shake. -->
      <Icon :key="shakes" name="bell" :extra="shakes ? 'bell-shake' : ''" />
      <span v-if="toastState.unread" class="bell-badge" aria-hidden="true">{{ badge }}</span>
    </button>
    <div :id="id" class="notifications" popover role="region" aria-label="Notifications" @toggle="onToggle">
      <div class="notifications-head row spread">
        <h2>Notifications</h2>
        <button type="button" class="icon-button" aria-label="Clear all" title="Clear all"
          :disabled="!toastState.notifications.length" @click="clearNotifications"><Icon name="trash" /></button>
      </div>
      <p v-if="!toastState.notifications.length" class="notifications-empty small muted">No notifications.</p>
      <ul v-else class="notifications-list" tabindex="0" aria-label="Past warnings and errors">
        <li v-for="entry in toastState.notifications" :key="entry.id" class="notification" :data-kind="entry.kind">
          <Icon :name="entry.kind === 'error' ? 'alert' : 'info'" />
          <div class="toast-copy"><p>{{ entry.text }}</p>
            <p class="small muted">{{ entry.detail ? entry.detail + " · " : "" }}{{ timeOf(entry.at) }}</p></div>
        </li>
      </ul>
    </div>
  </div>
</template>
