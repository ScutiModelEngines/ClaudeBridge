import {ref} from "vue"

const query = globalThis.matchMedia?.("(width < 700px)")

// The same width as styles/phone.css, for what CSS alone cannot change.
export const narrow = ref(!!query?.matches)
query?.addEventListener("change", ({matches}) => { narrow.value = matches })
