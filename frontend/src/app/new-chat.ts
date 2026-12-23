import {nextTick, watch, type Ref} from "vue"
import {isNewChat} from "../shell/new-chats"
import type {Store} from "../store/types"
import type {Draft} from "../thread/types"

/** The message box slides between the middle (a chat without messages) and the bottom, but not when the tab changes. */
export function useDockSlide(dock: Ref<HTMLElement | undefined>, fresh: () => boolean, chat: () => string | null) {
  watch([fresh, chat], async ([, id], [, before]) => {
    const box = dock.value
    if (!box || id !== before) return
    const from = box.getBoundingClientRect().bottom
    await nextTick()
    const shift = from - box.getBoundingClientRect().bottom
    if (shift) box.animate([{transform: `translateY(${shift}px)`}, {transform: "none"}],
      {duration: 320, easing: "cubic-bezier(.2, .8, .2, 1)"})
  })
}

/** Starting another new chat replaces the open one, unless something was typed or attached there. */
export function useSingleNewChat(store: Store, draftOf: (id: string) => Draft | undefined) {
  const isNew = (id: string | null) => store.state.sessions.some((row) => row.id === id && isNewChat(row, store.state))
  watch(() => store.state.activeId, (id, before) => {
    if (before === null || !isNew(id) || !isNew(before)) return
    const draft = draftOf(before)
    if (draft && !draft.text.trim() && !draft.files.length) store.actions.closeSession(before).catch(() => {})
  }, {flush: "post"})
}
