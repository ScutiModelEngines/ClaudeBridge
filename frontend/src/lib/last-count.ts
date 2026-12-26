import {ref, watch} from "vue"

const keyOf = (name: string) => "ccb.count." + name

function read(name: string, first: number): number {
  try {
    const saved = Number.parseInt(localStorage.getItem(keyOf(name)) ?? "", 10)
    return saved >= 0 ? saved : first
  } catch { return first }
}

/** How many rows a list had last time, for its placeholders. `count` is undefined while it loads. */
export function useLastCount(name: string, count: () => number | undefined, first = 3) {
  const last = ref(read(name, first))
  watch(count, (now) => {
    if (now === undefined) return
    last.value = now
    try { localStorage.setItem(keyOf(name), String(now)) } catch { /* private mode keeps it in memory */ }
  }, {immediate: true})
  return last
}
