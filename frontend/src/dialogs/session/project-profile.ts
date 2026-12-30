import {computed, reactive, ref, watch, type Ref} from "vue"
import type {ProjectProfile, ProjectProfileFields, Transport} from "../../api/types"

/** The profile values a session starts from: an explicit choice is never touched by a profile. */
export interface ProfileChoice {
  provider?: string
  model?: string
  effort?: string
  auto?: boolean
}

const isSandbox = (folder: string): boolean => folder.startsWith("forge://")

/** The host and the folder a form's field names. A sandbox folder is its own host. */
export function identityOf(folder: string): {host: string; folder: string} {
  const trimmed = folder.trim()
  if (!isSandbox(trimmed)) return {host: "local", folder: trimmed}
  const rest = trimmed.slice("forge://".length)
  const [host, ...paths] = rest.split("/")
  return {host, folder: "/" + paths.join("/")}
}

/** The fields of a saved profile, or nulls for a project without one (the form then shows defaults). */
export function profileFields(row: ProjectProfile): ProjectProfileFields {
  return {
    host: row.host,
    folder: row.folder,
    provider: row.provider ?? "codex",
    model: row.model ?? "default",
    effort: row.effort ?? "medium",
    auto: row.auto ?? false,
    mcps: row.mcps ?? [],
    auto_compact: row.auto_compact ?? 85,
  }
}

/** What a pending load means to the form: which row is on screen, and why. */
export interface ProfileLoad {
  row: ProjectProfile | null
  /** A load's answer that arrived after the folder moved on is dropped, so this marks the live one. */
  key: string
  pending: boolean
  error: string | null
}

/**
 * Loads the profile of one project folder as the folder changes, dropping a stale answer.
 *
 * The form passes a folder ref (typed or picked). Every change bumps a token: an answer for an older
 * token is ignored, so a rapid change of folder can never paint the wrong project's row. `override`
 * records a choice the person has already made here, so applying a profile never overwrites it.
 */
export function useProjectProfile(api: Transport, folder: Ref<string>, override: () => ProfileChoice) {
  const row = ref<ProjectProfile | null>(null)
  const loading = ref(false)
  const error = ref<string | null>(null)
  let token = 0

  const identity = computed(() => identityOf(folder.value))
  const saved = computed(() => row.value?.saved === true)
  const availability = computed(() => row.value?.availability ?? null)
  const unresolved = computed(() => {
    const found = availability.value
    return found ? !found.model_ok || found.mcp_stale.length > 0 : false
  })

  async function load() {
    const id = identity.value
    if (!id.folder) { row.value = null; error.value = null; loading.value = false; return }
    const mine = ++token
    loading.value = true
    error.value = null
    try {
      const answer = await api.readProjectProfile(id.folder)
      if (mine !== token) return // a newer folder is already on its way
      row.value = answer
    } catch (failure) {
      if (mine !== token) return
      row.value = null
      error.value = failure instanceof Error ? failure.message : "The project profile could not be loaded."
    } finally {
      if (mine === token) loading.value = false
    }
  }

  watch(folder, () => { void load() }, {immediate: true})

  async function save(): Promise<ProjectProfile | null> {
    const current = row.value
    const id = identity.value
    if (!current || !id.folder) return null
    const pick = override()
    const fields: ProjectProfileFields = {
      host: current.host, folder: current.folder,
      provider: pick.provider ?? current.provider ?? "codex",
      model: pick.model ?? current.model ?? "default",
      effort: pick.effort ?? current.effort ?? "medium",
      auto: pick.auto ?? current.auto ?? false,
      mcps: current.mcps ?? [],
      auto_compact: current.auto_compact ?? 85,
    }
    const answer = await api.saveProjectProfile(fields)
    row.value = answer
    return answer
  }

  async function reset(): Promise<ProjectProfile | null> {
    const current = row.value
    if (!current) return null
    const answer = await api.resetProjectProfile({host: current.host, folder: current.folder})
    row.value = answer
    return answer
  }

  return {row, loading, error, saved, availability, unresolved, identity, load, save, reset}
}
