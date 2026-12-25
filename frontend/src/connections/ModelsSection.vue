<script setup lang="ts">
import Icon from "../ui/Icon.vue"
import ModelField from "./ModelField.vue"
import {TIER_FIELDS} from "./shared"
import type {DefaultModel} from "./useDefaultModel"
import type {Tiers} from "./useTiers"

// The same for every provider; the panel puts its own buttons in the slot.
defineProps<{tiers: Tiers; defaultModel: DefaultModel}>()
</script>

<template>
  <section class="connections-section">
    <h4>Models</h4>
    <div class="connections-toolbar"><slot /></div>
    <div class="connections-fields">
      <ModelField v-model="defaultModel.value" class="wide" label="Default model" hint="New sessions start on this model."
        :options="[{value: '', label: 'Standard tier', group: -1}, ...tiers.options(defaultModel.value)]" />
      <ModelField v-for="[tier, label] in TIER_FIELDS" :key="tier" v-model="tiers.fields[tier]" :label="label"
        :options="tiers.options(tiers.fields[tier], tier)">
        <span v-if="tiers.offer(tier)" class="connections-offer small">
          <button type="button" class="connections-update" title="A newer version. Use it for this tier; Save applies it."
            @click="tiers.apply(tier)">Use {{ tiers.offer(tier) }}</button>
          <button type="button" class="connections-update" title="Stop offering this version" aria-label="Stop offering this version"
            @click="tiers.skip(tier)"><Icon name="close" /></button>
        </span>
      </ModelField>
    </div>
  </section>
</template>
