import {ref} from "vue"
import type {ApiMarketPage, Transport} from "../api/types"
import {toastError} from "../ui/toasts"

/** The API marketplace page: the cached catalog and its refresh. */
export function useApiMarketplace(api: Transport) {
  const page = ref<ApiMarketPage | null>(null)
  const loading = ref(false)
  const refreshing = ref(false)
  let latest = 0

  async function load(q = "", category = "", auth = "") {
    const id = ++latest
    loading.value = true
    try {
      const result = await api.browseApis(q, category, auth)
      if (id === latest) page.value = result
    } catch (failure) {
      if (id === latest) toastError(failure)
    } finally {
      if (id === latest) loading.value = false
    }
  }

  async function refresh(q = "", category = "", auth = "") {
    if (refreshing.value) return
    refreshing.value = true
    try {
      await api.refreshApis()
      const result = await api.browseApis(q, category, auth)
      page.value = result
    } catch (failure) {
      toastError(failure)
    } finally {
      refreshing.value = false
    }
  }

  return {page, loading, refreshing, load, refresh}
}
