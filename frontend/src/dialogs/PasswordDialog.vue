<script setup lang="ts">
import {computed, inject, ref, watch} from "vue"
import {TransportKey} from "../store/types"
import AppDialog from "../ui/AppDialog.vue"
import {useDialogs} from "../ui/dialogs"
import SecretField from "../ui/SecretField.vue"
import {toastError} from "../ui/toasts"

const api = inject(TransportKey)!
const dialogs = useDialogs()
const open = computed(() => dialogs.isOpen("password"))
const current = ref("")
const password = ref("")
const busy = ref(false)

watch(open, () => { current.value = password.value = "" })

async function submit() {
  if (busy.value || !current.value || !password.value) return
  busy.value = true
  try {
    await api.changePassword(current.value, password.value)
    dialogs.close("password")
  } catch (failure) {
    toastError(failure)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <AppDialog id="password-dialog" labelledby="password-heading" :open="open" @update:open="!$event && dialogs.close('password')">
    <h2 id="password-heading">Change password</h2>
    <p class="small muted settings-note">Every other device is signed out and needs the new password.</p>
    <form v-if="open" @submit.prevent="submit">
      <div class="fields">
        <SecretField v-model="current" label="Current password" name="current" placeholder="Your password now" autocomplete="current-password" />
        <SecretField v-model="password" label="New password" name="password" placeholder="Your new password" autocomplete="new-password" hint="10 characters or more." />
      </div>
      <div class="dialog-actions">
        <button type="button" data-close="password-dialog" :disabled="busy" @click="dialogs.close('password')">Cancel</button>
        <button type="submit" class="primary" :disabled="busy || !current || !password" :aria-busy="busy"><span>Change password</span><span class="spinner" aria-hidden="true" :hidden="!busy"></span></button>
      </div>
    </form>
  </AppDialog>
</template>
