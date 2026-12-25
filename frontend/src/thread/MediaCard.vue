<script setup lang="ts">
import {computed, inject, ref} from "vue"
import {demoMediaUrl} from "../api/fake-data"
import {API_BASE} from "../api/http"
import {FakeKey} from "../store/types"
import {mediaTag} from "./media-tag"

// `href` is the address of a session file; without it `file` names a generated file.
const props = defineProps<{file: string; href?: string; title?: string}>()
const fake = inject(FakeKey, false)

const failed = ref(false)
const tag = computed(() => mediaTag(props.file))
const name = computed(() => props.title || `Generated ${tag.value === "img" ? "image" : tag.value}: ${props.file}`)
// `file` comes only from the media event. Demo URLs are fixed fixtures, never event-supplied URLs.
const src = computed(() => fake ? demoMediaUrl(props.file) : props.href ?? API_BASE + "media/" + encodeURIComponent(props.file))
</script>

<template>
  <div v-if="tag && src" class="media-card">
    <p v-if="failed" class="small muted">Could not show {{ title || file }}. The file is not in the project folder.</p>
    <img v-else-if="tag === 'img'" class="media-preview" :src="src" :alt="name" @error="failed = true">
    <component :is="tag" v-else class="media-preview" :src="src" controls preload="metadata" :aria-label="name" @error="failed = true" />
  </div>
</template>
