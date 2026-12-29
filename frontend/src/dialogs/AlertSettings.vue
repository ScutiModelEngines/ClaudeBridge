<script setup lang="ts">
import {computed, ref} from "vue"
import {alertSettings, type AlertKind} from "../app/alert-settings"
import {requestNotificationPermission} from "../app/alerts"
import Icon from "../ui/Icon.vue"
import {toast} from "../ui/toasts"

const settings = alertSettings()
const store = settings.state

const ROWS: {key: AlertKind; label: string; hint: string}[] = [
  {key: "permission", label: "Approvals", hint: "A chat needs your permission"},
  {key: "question", label: "Questions", hint: "A chat is asking you something"},
  {key: "done", label: "Finished work", hint: "A run has ended"},
]

const permission = ref(typeof Notification === "undefined" ? "unsupported" : Notification.permission)
const asking = ref(false)
const failed = ref(false)
const unsupported = computed(() => permission.value === "unsupported")
const hint = computed(() => {
  if (unsupported.value) return "This browser shows no desktop notifications. A beep and the tab title still tell you."
  if (permission.value === "denied") return "Desktop notifications are blocked for this page. Allow them in the browser's site settings."
  if (permission.value === "granted") return "Desktop notifications are on. A muted chat keeps its unread mark here."
  return "Desktop notifications are asked for only when you press Allow."
})

function toggle(key: AlertKind) {
  // The row shows the wanted value at once; a failed save keeps it visibly unsaved and retryable.
  failed.value = !settings.saveAlerts({...settings.snapshot(), [key]: !store[key]})
}
function toggleQuota() {
  failed.value = !settings.saveQuota({visible: !store.visible})
}
function retry() {
  const alerts = settings.saveAlerts(settings.snapshot())
  const quota = settings.saveQuota({visible: store.visible})
  failed.value = !alerts || !quota
}

const here = computed(() => settings.scope === "device" ? "Saved on this device only, never sent anywhere."
  : "This shared server cannot tell users apart, so these settings last for this session only.")

// The permission prompt only ever follows a press on this button.
async function allow() {
  if (asking.value) return
  asking.value = true
  try {
    permission.value = (await requestNotificationPermission()) ?? "unsupported"
    if (permission.value === "granted") toast("warning", "Desktop notifications are on.")
  } catch { /* the browser refused; the hint below says so */ }
  finally { asking.value = false }
}
</script>

<template>
  <section class="settings-alerts" aria-labelledby="settings-alerts-heading">
    <h3 id="settings-alerts-heading">Desktop alerts</h3>
    <p class="small muted">{{ here }}</p>
    <div class="alert-rows">
      <label v-for="row in ROWS" :key="row.key" class="alert-row">
        <span class="alert-copy"><span>{{ row.label }}</span><small class="muted">{{ row.hint }}</small></span>
        <span class="alert-switch">
          <input type="checkbox" role="switch" :checked="store[row.key]" :aria-label="`Desktop alert: ${row.label}`"
            @change="toggle(row.key)">
          <span class="alert-switch-thumb" aria-hidden="true"></span>
        </span>
      </label>
    </div>
    <p class="small muted alert-permission" role="status">{{ hint }}</p>
    <button v-if="permission === 'default'" type="button" class="secondary" :disabled="asking" :aria-busy="asking" @click="allow">
      <Icon name="bell" />Allow desktop notifications
    </button>
    <label class="alert-row">
      <span class="alert-copy"><span>Quota countdowns</span><small class="muted">Time left and the local reset time for each limit</small></span>
      <span class="alert-switch">
        <input type="checkbox" role="switch" :checked="store.visible" aria-label="Show quota countdowns" @change="toggleQuota()">
        <span class="alert-switch-thumb" aria-hidden="true"></span>
      </span>
    </label>
    <p v-if="failed" class="small error alert-failed" role="alert">These preferences are not saved and will be lost when you close the page.
      <button type="button" class="secondary" @click="retry">Try again</button>
    </p>
  </section>
</template>
