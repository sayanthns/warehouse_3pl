<script setup lang="ts">
import { formatQty } from "@/app/format";
import type { TaskLine } from "@/app/types";

defineProps<{ lines?: TaskLine[] }>();
</script>

<template>
  <ul class="rows">
    <li v-for="line in lines" :key="line.row" class="count-head">
      <p><strong>{{ line.item_name }}</strong><small>{{ line.item_code }}</small></p>
      <p class="job-side"><span class="job-qty num">{{ formatQty(line.qty) }}</span><small>{{ line.uom }}</small></p>
    </li>
  </ul>
</template>
