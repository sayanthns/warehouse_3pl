<script setup lang="ts">
import { toast } from "@/app/toast";
</script>

<template>
  <RouterView v-slot="{ Component, route }">
    <component :is="Component" :key="route.path" />
  </RouterView>
  <div class="toast-area" role="status" aria-live="polite">
    <p v-if="toast.text" class="toast" :class="{ error: toast.isError }">{{ toast.text }}</p>
  </div>
</template>
