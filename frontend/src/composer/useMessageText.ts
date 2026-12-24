import {inject, onMounted, onUnmounted, ref, watch, type Ref} from "vue"
import type {Attachment} from "../api/types"
import {toMarkdown, toPromptText} from "../lib/prompt-fences"
import {FakeKey, type Store} from "../store/types"
import {useDraftStore} from "./drafts"
import type {useAttachments} from "./useAttachments"

type AttachmentLists = Pick<ReturnType<typeof useAttachments>, "attachments" | "setFiles">
export interface Draft {text: string; files: Attachment[]}

// The text and files of the message box, kept per session while another one is open.
export function useMessageText(store: Store, activeId: Ref<string | null>, {attachments, setFiles}: AttachmentLists) {
  const {drafts, sending, read: readDraft, persist, drop} = useDraftStore(inject(FakeKey, false))
  const text = ref("")
  const markdown = () => toMarkdown(text.value)

  function setText(value: string) {
    text.value = toPromptText(value.replace(/\r\n?/g, "\n"))
  }
  function read(id: string): Draft {
    return {text: id === activeId.value ? markdown() : readDraft(id), files: attachments.get(id) ?? []}
  }
  function fill(id: string, draft: Draft) {
    if (id === activeId.value) setText(draft.text)
    else drafts.set(id, draft.text)
    setFiles(id, draft.files)
    persist(id, draft.text)
  }
  // Empties the box for a message on its way; `settle` puts it back when it did not arrive.
  function take(id: string, value: string) {
    const previous = markdown()
    sending.set(id, previous || value)
    const files = attachments.get(id) ?? []
    attachments.delete(id)
    setText("")
    function settle(success: boolean) {
      sending.delete(id)
      if (!success) {
        const draft = activeId.value === id ? markdown() : drafts.get(id)
        const next = [previous || value, draft].filter(Boolean).join("\n")
        if (activeId.value === id) setText(next)
        else drafts.set(id, next)
        setFiles(id, [...files, ...(attachments.get(id) ?? [])])
      }
      if (store.state.byId[id]) persist(id, activeId.value === id ? markdown() : drafts.get(id))
    }
    return {files, settle}
  }

  watch(activeId, (id, previous) => {
    if (previous != null && store.state.byId[previous]) {
      drafts.set(previous, markdown())
      persist(previous, markdown())
    }
    setText(readDraft(id))
  }, {immediate: true})
  watch(() => Object.keys(store.state.byId), (ids, before) => {
    for (const id of before.filter((each) => !ids.includes(each))) {
      drop(id)
      attachments.delete(id)
    }
  })
  const save = () => persist(activeId.value, markdown())
  onMounted(() => window.addEventListener("pagehide", save))
  onUnmounted(() => window.removeEventListener("pagehide", save))

  return {text, markdown, setText, read, fill, take}
}
