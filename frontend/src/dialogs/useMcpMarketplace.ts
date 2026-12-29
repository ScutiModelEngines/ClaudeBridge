import {ref} from "vue"
import type {MarketPage, McpConnect, Transport} from "../api/types"
import {toastError} from "../ui/toasts"

/** The MCP marketplace page: the cached catalog, its refresh, and connecting one entry. */
export function useMcpMarketplace(api: Transport) {
  const page = ref<MarketPage | null>(null)
  const loading = ref(false)
  const refreshing = ref(false)
  const connecting = ref("")
  let latest = 0

  async function load(q = "", category = "") {
    const id = ++latest
    loading.value = true
    try {
      const result = await api.browseMcp(q, category)
      if (id === latest) page.value = result
    } catch (failure) {
      if (id === latest) toastError(failure)
    } finally {
      if (id === latest) loading.value = false
    }
  }

  async function refresh(q = "", category = "") {
    if (refreshing.value) return
    refreshing.value = true
    try {
      await api.refreshMcp()
      const result = await api.browseMcp(q, category)
      page.value = result
    } catch (failure) {
      toastError(failure)
    } finally {
      refreshing.value = false
    }
  }

  async function connect(repo: string): Promise<McpConnect | null> {
    if (connecting.value) return null
    connecting.value = repo
    try {
      return await api.connectMcp(repo)
    } catch (failure) {
      toastError(failure)
      return null
    } finally {
      connecting.value = ""
    }
  }

  return {page, loading, refreshing, connecting, load, refresh, connect}
}
