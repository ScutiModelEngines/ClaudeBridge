import {ref} from "vue"
import type {Transport} from "../../api/types"

/** The folders last chosen or used, newest first. The bridge keeps them. */
export const recentFolders = ref<string[]>([])

export async function rememberFolder(api: Pick<Transport, "rememberFolder">, folder: string) {
  recentFolders.value = (await api.rememberFolder(folder)).folders
}
