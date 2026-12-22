import { nextTick, onMounted, onUnmounted, ref, watch, type Ref, type WatchSource } from "vue";

interface ScrollOptions {
  thread: Ref<HTMLElement | undefined>;
  sessionId: () => string | null;
  /** Anything that grows the thread. */
  content: WatchSource[];
  /** True while the reader is somewhere the view must not leave (a search match). */
  hold: () => boolean;
}

// Keeps the thread at its end while the reader is there, and restores each session's position.
export function useThreadScroll({thread, sessionId, content, hold}: ScrollOptions) {
  const atEnd = ref(true);
  const positions = new Map<string, number>();

  const nearLatest = () => {
    const element = thread.value;
    return !element || element.scrollHeight - element.clientHeight - element.scrollTop < 80;
  };

  function sync() {
    const element = thread.value;
    if (!element) return;
    atEnd.value = nearLatest();
    const scrollable = element.scrollHeight - element.clientHeight > 1;
    element.toggleAttribute("data-fade-top", scrollable && element.scrollTop > 1);
    element.toggleAttribute("data-fade-bottom", scrollable && element.scrollTop + element.clientHeight < element.scrollHeight - 1);
  }

  function jump() {
    const element = thread.value;
    if (!element) return;
    element.focus({preventScroll: true});
    element.scrollTop = element.scrollHeight;
    sync();
  }

  // False until the session's history has arrived and its position is set.
  let restore: number | null | undefined;

  watch(sessionId, (next, previous) => {
    if (previous && thread.value) positions.set(previous, thread.value.scrollTop);
    restore = next ? positions.get(next) ?? null : null;
  }, {flush: "sync"});

  watch(content, async () => {
    const element = thread.value;
    if (!element) return;
    const follow = nearLatest() && !hold();
    await nextTick();
    if (restore !== undefined) {
      element.scrollTop = restore ?? element.scrollHeight;
      restore = undefined;
    } else if (follow) element.scrollTop = element.scrollHeight;
    sync();
  }, {flush: "pre"});

  let resize: ResizeObserver | undefined;
  onMounted(() => {
    resize = new ResizeObserver(sync);
    resize.observe(thread.value!);
    for (const child of thread.value!.children) resize.observe(child);
    thread.value!.scrollTop = thread.value!.scrollHeight;
  });
  onUnmounted(() => resize?.disconnect());

  return {atEnd, sync, jump};
}
