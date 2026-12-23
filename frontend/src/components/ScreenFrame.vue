<script setup lang="ts">
import { ArrowLeft } from "lucide-vue-next";
import { useRouter } from "vue-router";

const props = defineProps<{
  title: string;
  /** The document number, under the title. */
  subtitle?: string;
  /** Where the back button goes when the app was opened on this screen. */
  back?: string;
  loading?: boolean;
  error?: string;
}>();
defineEmits<{ retry: [] }>();

const router = useRouter();
function goBack(): void {
  if (window.history.state?.back) router.back();
  else router.replace(props.back ?? "/");
}
</script>

<template>
  <header class="bar">
    <button v-if="back" type="button" class="icon-button" aria-label="Back" @click="goBack">
      <ArrowLeft :size="26" aria-hidden="true" />
    </button>
    <div class="bar-title"><h1>{{ title }}</h1><small v-if="subtitle">{{ subtitle }}</small></div>
    <slot name="action" />
  </header>
  <main class="screen">
    <div v-if="error" class="state">
      <h2>Could not load this</h2>
      <p>{{ error }}</p>
      <button type="button" class="button" @click="$emit('retry')">Try again</button>
    </div>
    <div v-else-if="loading" class="skeleton" aria-busy="true">
      <span class="visually-hidden">Loading</span>
      <i v-for="n in 4" :key="n" />
    </div>
    <slot v-else />
  </main>
  <footer v-if="$slots.footer && !loading && !error" class="action-bar"><slot name="footer" /></footer>
  <slot name="tabs" />
</template>
