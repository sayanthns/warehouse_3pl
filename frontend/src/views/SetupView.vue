<script setup lang="ts">
import { Warehouse } from "lucide-vue-next";
import { ref } from "vue";
import { useRouter } from "vue-router";
import { useAction } from "@/app/load";
import { getOrigin, getSite, saveSite, saveToken } from "@/app/platform";

const router = useRouter();
const address = ref(getSite());
const { busy, run } = useAction();

const save = () =>
  run(async () => {
    const origin = getOrigin(address.value);
    const answer = await fetch(`${origin}/api/method/warehouse_3pl.api.mobile.site_info`, {
      signal: AbortSignal.timeout(15_000),
    })
      .then((response) => response.json())
      .catch(() => null);
    // Checked before saving: a wrong address would leave the app without a way out
    if (answer?.message?.app !== "warehouse_3pl") {
      throw new Error("Warehouse 3PL was not found at this address. Check the spelling and the Wi-Fi.");
    }
    await saveSite(origin);
    await saveToken(null);
    router.replace({ name: "login" });
  });
</script>

<template>
  <header class="entry-top">
    <Warehouse :size="44" aria-hidden="true" />
    <h1>Connect to your warehouse</h1>
  </header>
  <main class="entry">
    <form @submit.prevent="save">
      <label class="field">
        <span>Site address</span>
        <input v-model="address" type="text" name="site" inputmode="url" autocomplete="url" autocapitalize="off" spellcheck="false" placeholder="wms.company.com" required />
      </label>
      <button type="submit" class="button primary" :disabled="busy">{{ busy ? "Checking" : "Continue" }}</button>
    </form>
  </main>
</template>
