<script setup lang="ts">
import type {Connection} from "../api/types"
import ConnectionSection from "./ConnectionSection.vue"
import ModelsSection from "./ModelsSection.vue"
import {connectionHints} from "./shared"
import {useDefaultModel} from "./useDefaultModel"
import {useTiers} from "./useTiers"

// The real form without values: it has the size of the panel that follows.
const props = defineProps<{provider: Connection}>()
const tiers = useTiers(props.provider)
const defaultModel = useDefaultModel(props.provider)
</script>

<template>
  <div class="connections-card loading-form" inert>
    <ModelsSection :tiers="tiers" :default-model="defaultModel" />
    <ConnectionSection v-if="!['codex', 'claude'].includes(provider.kind)" url="" window="" api-key="" :has-key="false" v-bind="connectionHints(provider.kind)" />
  </div>
</template>
