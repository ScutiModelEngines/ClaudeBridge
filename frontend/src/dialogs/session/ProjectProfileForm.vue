<script setup lang="ts">
// The Project profile panel of the new session form: the saved launch settings of the folder's project.
// It is a section of that form, not a dialog of its own: it loads when the folder changes, shows what
// of the saved profile cannot be used right now, and saves or resets the profile of this one project.
import {computed, inject, ref, watch} from "vue"
import type {ProjectProfile, Transport} from "../../api/types"
import {TransportKey} from "../../store/types"
import {useDialogs} from "../../ui/dialogs"
import Icon from "../../ui/Icon.vue"
import {toast, toastError} from "../../ui/toasts"
import {useProjectProfile, type ProfileChoice} from "./project-profile"

const props = defineProps<{
  folder: string
  /** The form's current, explicitly chosen values, so saving keeps them over the stored profile. */
  choice: ProfileChoice
}>()
const emit = defineEmits<{applied: [profile: ProjectProfile]; resolved: []}>()

const api = inject(TransportKey) as Transport
const profile = useProjectProfile(api, computed(() => props.folder), () => props.choice)

const saving = ref(false)
const expanded = ref(false)
const row = computed(() => profile.row.value)
const saved = computed(() => row.value?.saved === true)
const availability = computed(() => row.value?.availability ?? null)

// A profile of this folder is offered to the session form; the form itself decides what it keeps.
watch(row, (value) => { if (value?.saved) emit("applied", value) }, {immediate: true})

function label(provider: string | null | undefined): string {
  if (!provider) return "—"
  const names: Record<string, string> = {freemodels: "FreeRouter", codex: "Codex", claude: "Claude"}
  return names[provider] ?? provider[0].toUpperCase() + provider.slice(1)
}

async function save() {
  if (saving.value || !saved.value) return
  saving.value = true
  try {
    const answer = await profile.save()
    if (answer) {
      emit("applied", answer)
    }
  } catch (failure) {
    toastError(failure)
  } finally {
    saving.value = false
  }
}

async function reset() {
  if (saving.value) return
  const ok = await useDialogs().askConfirm({
    title: "Reset the project profile",
    text: "The saved settings of this project are forgotten. Sessions that already run keep theirs.",
    label: "Reset",
    run: () => {},
  })
  if (!ok) return
  saving.value = true
  try {
    const answer = await profile.reset()
    if (answer) {
      emit("applied", answer)
    }
  } catch (failure) {
    toastError(failure)
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <section class="profile-panel" aria-labelledby="project-profile-heading">
    <div class="row spread">
      <h3 id="project-profile-heading">Project profile</h3>
      <button type="button" class="icon-button" :aria-expanded="expanded" aria-controls="project-profile-body"
        :title="expanded ? 'Hide the project profile' : 'Show the project profile'"
        @click="expanded = !expanded"><Icon :name="expanded ? 'chevron' : 'chevron'" /></button>
    </div>
    <p class="small muted" role="status">
      <template v-if="profile.loading.value">Loading the profile of this folder…</template>
      <template v-else-if="profile.error.value">The profile could not be loaded. <button type="button" class="link" @click="profile.load()">Try again</button></template>
      <template v-else-if="!saved">No profile is saved for this folder. Set the choices you want and save them.</template>
      <template v-else>A saved profile applies to new sessions of this folder only.</template>
    </p>
    <div v-if="saved" id="project-profile-body" class="profile-body" :hidden="!expanded">
      <dl class="profile-values">
        <div><dt>Provider</dt><dd>{{ label(row?.provider) }}</dd></div>
        <div><dt>Model</dt><dd>{{ row?.model }}</dd></div>
        <div><dt>Effort</dt><dd>{{ row?.effort }}</dd></div>
        <div><dt>Auto</dt><dd>{{ row?.auto ? "On" : "Off" }}</dd></div>
        <div><dt>MCP servers</dt><dd>{{ row?.mcps?.length ? row.mcps.join(", ") : "None" }}</dd></div>
      </dl>
      <p v-if="availability && !availability.model_ok" class="small error" role="alert">
        {{ availability.model_problem }} Resolve it before launching, or change the profile.
      </p>
      <p v-if="availability?.mcp_stale.length" class="small error" role="alert">
        No longer available: {{ availability.mcp_stale.join(", ") }}.
      </p>
      <p v-if="availability?.mcp_disabled.length" class="small muted">
        Switched off now, so a new session skips them: {{ availability.mcp_disabled.join(", ") }}.
      </p>
      <div class="row">
        <button type="button" class="secondary" :disabled="saving" :aria-busy="saving" @click="save">
          <Icon name="check" />Save as this folder's profile
        </button>
        <button type="button" class="secondary error" :disabled="saving" @click="reset"><Icon name="trash" />Reset</button>
      </div>
    </div>
    <p v-if="!saved" class="small">
      <button type="button" class="secondary" :disabled="saving" @click="save"><Icon name="check" />Save this folder's profile</button>
    </p>
  </section>
</template>
