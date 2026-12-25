<script setup lang="ts">
import {useId} from "vue"
import SelectMenu from "../ui/SelectMenu.vue"
import {TIER_FIELDS} from "./shared"
import type {Tiers} from "./useTiers"

defineProps<{tiers: Tiers}>()
const id = useId()
</script>

<template>
  <div class="connections-tiers" :data-pick="tiers.pick || undefined">
    <div v-for="[tier, label] in TIER_FIELDS" :key="tier" class="connections-field">
      <label class="connections-label" :for="tiers.pick ? undefined : `${id}-${tier}`">{{ label }}</label>
      <SelectMenu v-if="tiers.pick" v-model:value="tiers.fields[tier]" :label="label" :options="tiers.options(tier)" />
      <input v-else :id="`${id}-${tier}`" v-model="tiers.fields[tier]" type="text" :name="tier" :list="`${id}-models`"
        autocomplete="off" spellcheck="false">
      <div v-if="tiers.offer(tier)" class="connections-offer">
        <button type="button" class="connections-update small" title="Use this model for the tier. Save models to apply it."
          @click="tiers.apply(tier)">Newer version: {{ tiers.offer(tier) }}</button>
        <button type="button" class="connections-update small" title="Use this model for the tier. Save models to apply it."
          @click="tiers.apply(tier)">Apply</button>
        <button type="button" class="connections-update small" title="Stop offering this version."
          @click="tiers.skip(tier)">Disregard</button>
      </div>
    </div>
    <datalist v-if="!tiers.pick" :id="`${id}-models`">
      <option v-for="model in tiers.models" :key="model" :value="model" />
    </datalist>
  </div>
</template>
