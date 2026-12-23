<script setup lang="ts">
import { formatQty } from "@/app/format";

defineProps<{ label: string; done: number; total: number }>();
</script>

<template>
  <div class="progress" :class="{ full: done >= total }">
    <p><span>{{ label }}</span><span class="num">{{ formatQty(done) }} of {{ formatQty(total) }}</span></p>
    <progress :value="done" :max="total || 1" :aria-label="label" />
  </div>
</template>
