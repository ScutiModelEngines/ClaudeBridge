import {ref} from "vue"
import type {FailoverDestination, FailoverSettings, FailoverVerdict, Transport} from "../api/types"
import {toastError} from "../ui/toasts"

/** The original provider and, when it switched, where the active request ran and why. Per turn, never saved. */
export interface FailoverTurn {
  original: {provider: string; model: string} | null
  actual: {provider: string; model: string} | null
  reason: string | null
  attempts: {provider: string; model: string; reason: string}[]
}

const emptyTurn = (): FailoverTurn => ({original: null, actual: null, reason: null, attempts: []})

/** The failover list and the last decision of the session. Consent never outlives an edit: every edit resets it. */
export function useFailover(api: Transport) {
  const busy = ref(false)
  const failover = ref<FailoverSettings | null>(null)
  const verdict = ref<FailoverVerdict | null>(null)
  const onTurn = ref<FailoverTurn>(emptyTurn())

  async function load() {
    busy.value = true
    try { failover.value = await api.getFailover() } catch (failure) { toastError(failure) }
    finally { busy.value = false }
  }

  async function save(fields: {enabled: boolean; destinations: FailoverDestination[]}): Promise<boolean> {
    if (busy.value) return false
    busy.value = true
    try {
      failover.value = await api.saveFailover(fields)
      verdict.value = null
      return true
    } catch (failure) {
      toastError(failure)
      return false
    } finally {
      busy.value = false
    }
  }

  async function classify(status: number | null, code: string | null): Promise<FailoverVerdict | null> {
    try {
      verdict.value = await api.classifyFailover(status, code)
      return verdict.value
    } catch (failure) {
      toastError(failure)
      return null
    }
  }

  /** Called on every edit to the list or switch: the next request asks for consent again. */
  function resetConsent() {
    onTurn.value = emptyTurn()
  }

  /** The activity record of one request: its original place, the one that answered, and what was tried. */
  function record(original: {provider: string; model: string}, actual: {provider: string; model: string} | null,
    reason: string | null, attempts: {provider: string; model: string; reason: string}[] = []) {
    onTurn.value = {original, actual, reason, attempts: attempts.map((each) => ({...each}))}
  }

  function clearTurn() {
    onTurn.value = emptyTurn()
  }

  return {busy, failover, verdict, onTurn, load, save, classify, resetConsent, record, clearTurn}
}
