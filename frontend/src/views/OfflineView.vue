<script setup lang="ts">
import { WifiOff } from "lucide-vue-next";
import { useRoute, useRouter } from "vue-router";

const route = useRoute();
const router = useRouter();
</script>

<template>
  <header class="entry-top">
    <WifiOff :size="44" aria-hidden="true" />
    <h1>No connection</h1>
  </header>
  <main class="entry">
    <p class="note">The app needs the server to show your work. Check the Wi-Fi.</p>
    <button type="button" class="button primary" @click="router.replace(String(route.query.next ?? '/'))">Try again</button>
  </main>
</template>
