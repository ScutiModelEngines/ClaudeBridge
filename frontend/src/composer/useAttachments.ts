import {computed, reactive, ref, type Ref} from "vue"
import type {Attachment} from "../api/types"
import {toast} from "../ui/toasts"
import {addAttachments} from "./attachments"

// Attachments wait as tiles above the box, per session, and go with its next message.
export function useAttachments(activeId: Ref<string | null>, focusBox: () => void) {
  const attachments = reactive(new Map<string, Attachment[]>())
  const files = computed(() => (activeId.value !== null && attachments.get(activeId.value)) || [])
  const dropping = ref(false)

  function setFiles(id: string, list: Attachment[] | undefined) {
    if (list?.length) attachments.set(id, list)
    else attachments.delete(id)
  }
  async function addFiles(incoming: File[]) {
    const id = activeId.value
    if (id === null || !incoming.length) return
    const list = [...(attachments.get(id) ?? [])]
    const skipped = await addAttachments(list, incoming)
    setFiles(id, list)
    if (skipped.length) toast("warning", "Not attached: " + skipped.join(", ") + " (too many, too large, or not text or a picture).")
  }
  function removeFile(index: number) {
    if (activeId.value === null) return
    setFiles(activeId.value, files.value.filter((_, at) => at !== index))
    focusBox()
  }
  function onFiles(event: Event) {
    const field = event.target as HTMLInputElement
    void addFiles([...(field.files ?? [])])
    field.value = ""
  }
  function onPaste(event: ClipboardEvent) {
    const pasted = [...(event.clipboardData?.files ?? [])]
    if (!pasted.length) return
    event.preventDefault()
    void addFiles(pasted)
  }
  function onDragOver(event: DragEvent) {
    if (!event.dataTransfer?.types.includes("Files")) return
    event.preventDefault()
    dropping.value = true
  }
  function onDrop(event: DragEvent) {
    dropping.value = false
    if (!event.dataTransfer?.files.length) return
    event.preventDefault()
    void addFiles([...event.dataTransfer.files])
  }
  return {attachments, files, dropping, setFiles, removeFile, onFiles, onPaste, onDragOver, onDrop}
}
