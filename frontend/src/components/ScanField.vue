<script setup lang="ts">
import { Camera, ScanBarcode } from "lucide-vue-next";
import { ref } from "vue";
import { hasCamera, scanWithCamera, useHandheldScanner } from "@/app/scan";

defineProps<{ label: string; busy?: boolean }>();
const emit = defineEmits<{ code: [code: string] }>();

const text = ref("");
const canUseCamera = hasCamera();

function send(code: string | null): void {
  text.value = "";
  if (code?.trim()) emit("code", code.trim());
}
useHandheldScanner(send);
</script>

<template>
  <form class="scan" @submit.prevent="send(text)">
    <label>
      <span>{{ label }}</span>
      <span class="scan-box">
        <ScanBarcode :size="24" aria-hidden="true" />
        <input v-model="text" type="text" name="code" autocomplete="off" autocapitalize="off" enterkeyhint="go" spellcheck="false" />
      </span>
    </label>
    <button v-if="canUseCamera && !text" type="button" class="button" @click="scanWithCamera().then(send)"><Camera :size="24" aria-hidden="true" /><span class="visually-hidden">Scan with the camera</span></button>
    <button v-else type="submit" class="button" :disabled="busy">Enter</button>
  </form>
</template>
