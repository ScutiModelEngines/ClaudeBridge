<script setup lang="ts">
import {computed, inject} from "vue"
import {demoMediaUrl} from "../api/fake-data"
import {API_BASE} from "../api/http"
import {FakeKey} from "../store/types"

const props = defineProps<{file: string}>()
const fake = inject(FakeKey, false)

const tag = computed(() => /\.(png|jpe?g|webp|gif)$/i.test(props.file) ? "img"
  : /\.(wav|mp3|ogg|flac|m4a|aac)$/i.test(props.file) ? "audio"
    : /\.(mp4|webm)$/i.test(props.file) ? "video" : null)
// `file` comes only from the media event. Demo URLs are fixed fixtures, never event-supplied URLs.
const src = computed(() => fake ? demoMediaUrl(props.file) : API_BASE + "media/" + encodeURIComponent(props.file))
</script>

<template>
  <div v-if="tag && src" class="media-card">
    <img v-if="tag === 'img'" class="media-preview" :src="src" :alt="'Generated image: ' + file">
    <component :is="tag" v-else class="media-preview" :src="src" controls preload="metadata"
      :aria-label="`Generated ${tag}: ${file}`" />
  </div>
</template>
