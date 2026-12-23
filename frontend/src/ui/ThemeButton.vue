<script setup lang="ts">
import Icon from "./Icon.vue"
import {nextTheme, theme, themeLabel} from "./theme"
</script>

<template>
  <button type="button" class="icon-button theme-button" :aria-label="themeLabel" :title="themeLabel" @click="nextTheme"><Icon :name="`theme-${theme}`" /></button>
</template>
